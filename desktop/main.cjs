const { app, BrowserWindow, dialog, shell, Menu, session, ipcMain } = require('electron')
const { spawn, spawnSync } = require('node:child_process')
const { watch, existsSync, readFileSync, writeFileSync, appendFileSync } = require('node:fs')
const { join } = require('node:path')
const { createInterface } = require('node:readline')
const { setTimeout: delay } = require('node:timers/promises')

const { pathToFileURL } = require('node:url')
const { createRequire } = require('node:module')
// 保留本地诊断，渲染进程崩溃时用软件图形模式重启一次。
const software = app.commandLine.hasSwitch('paperthread-software')
if (software) {
  app.commandLine.appendSwitch('use-angle', 'swiftshader')
  app.commandLine.appendSwitch('enable-unsafe-swiftshader')
}
function diagnostic(message) {
  try {
    appendFileSync(join(app.getPath('userData'), 'desktop.log'), new Date().toISOString() + ' ' + message + '\n')
  } catch (error) {
    console.error(error)
  }
}
const sourceConfig = join(app.getPath('userData'), 'source-folder.txt')
const source = app.isPackaged && existsSync(sourceConfig) ? readFileSync(sourceConfig, 'utf8') : ''
const dev = !app.isPackaged || Boolean(source)
const win = process.platform === 'win32'
const root = source || app.getAppPath()
// Windows AMD iGPU driver TDR (LiveKernelEvent 141) can black-screen the desktop under 3D graph load.
if (win && process.env.PT_HARDWARE_GL !== '1') {
  app.commandLine.appendSwitch('use-angle', 'swiftshader')
  app.commandLine.appendSwitch('enable-unsafe-swiftshader')
  app.commandLine.appendSwitch('disable-gpu-shader-disk-cache')
  // Keep UI compositing on CPU: global SwiftShader ANGLE alone makes window presentation a solid gray/black block on this AMD + Win11 build.
  app.commandLine.appendSwitch('disable-gpu-compositing')
}
let window, service, vite, timer
let quitting = false
let failed = false

function fail(error) {
  if (quitting || failed) return
  failed = true
  console.error(error)
  diagnostic(String(error))
  if (source) writeFileSync(sourceConfig, '')
  dialog.showErrorBox('PaperThread 启动失败', String(error) + (source ? '\n已解除源码关联，下次打开将使用安装版。' : ''))
  app.quit()
}

// The child owns its port. Keep it across Python edits so the proxy stays valid.
async function startBackend(port = 0) {
  const command = dev ? join(root, win ? '.venv/Scripts/python.exe' : '.venv/bin/python')
    : join(process.resourcesPath, 'service', win ? 'service.exe' : 'service')
  const args = dev ? ['-m', 'desktop.server', String(port)]
    : ['0', join(process.resourcesPath, 'web')]
  const child = spawn(command, args, {
    cwd: dev ? root : app.getPath('userData'), windowsHide: true,
    env: { ...process.env, PYTHONUTF8: '1' },
  })
  service = child
  let errors = ''
  let live = false
  child.stderr.on('data', data => { errors = (errors + data).slice(-1800) })
  child.on('error', fail)
  child.on('exit', () => {
    if (service === child) service = null
    if (live && !quitting) fail(errors || 'Python 服务已退出，请检查依赖')
  })
  const lines = createInterface({ input: child.stdout })
  for await (const line of lines) {
    if (!/^\d+$/.test(line)) continue
    const api = 'http://127.0.0.1:' + line
    const deadline = Date.now() + 15000
    while (Date.now() < deadline) {
      if (quitting) return api
      const ok = await fetch(api + '/openapi.json', { signal: AbortSignal.timeout(1500) })
        .then(r => r.ok).catch(() => false)
      if (ok) {
        live = true
        return api
      }
      await delay(100)
    }
    throw Error(errors || '后端启动超时')
  }
  if (quitting) return
  throw Error(errors || 'Python 服务未启动完成就退出了')
}

function stopBackend(child) {
  // On Windows a venv launcher can have a second Python process.
  if (!child?.pid || child.exitCode !== null) return
  if (win) spawnSync('taskkill', ['/PID', String(child.pid), '/T', '/F'], { windowsHide: true })
  else child.kill()
}

function setupSourceMenu() {
  if (!app.isPackaged) return
  const template = process.platform === 'darwin' ? [{ role: 'appMenu' }] : []
  template.push({ label: '工作目录', submenu: [
    { label: '关联本地源码…', click: async () => {
      const { canceled, filePaths } = await dialog.showOpenDialog({ properties: ['openDirectory'] })
      if (canceled) return
      const folder = filePaths[0]
      const required = ['desktop/server.py', 'node_modules/vite/package.json',
        win ? '.venv/Scripts/python.exe' : '.venv/bin/python']
      if (!required.every(file => existsSync(join(folder, file)))) {
        dialog.showErrorBox('源码目录尚未初始化', '请选择已安装开发依赖的 PaperThread 仓库。安装版可直接使用，源码初始化方法见 README。')
        return
      }
      writeFileSync(sourceConfig, folder)
      app.relaunch()
      app.quit()
    }},
    { label: '切回安装版', enabled: Boolean(source), click: () => {
      writeFileSync(sourceConfig, '')
      app.relaunch()
      app.quit()
    }},
  ]}, { role: 'editMenu' }, { role: 'viewMenu' })
  Menu.setApplicationMenu(Menu.buildFromTemplate(template))
}

async function launch() {
  setupSourceMenu()
  let urlBackend
  try {
    urlBackend = await startBackend()
  } catch (error) {
    if (quitting || failed) return
    stopBackend(service)
    service = null
    await delay(600)
    if (quitting) return
    try {
      urlBackend = await startBackend()
    } catch (second) {
      return fail(second)
    }
  }
  let url = urlBackend
  if (!url) return
  if (dev) {
    const resolve = createRequire(join(root, 'package.json')).resolve
    const { createServer } = await import(pathToFileURL(resolve('vite')).href)
    vite = await createServer({ root, server: {
      host: '127.0.0.1', port: 5196, proxy: { '/api': url },
    } })
    await vite.listen()
    url = vite.resolvedUrls.local[0]
    watch(join(root, 'backend'), (_, file) => {
      if (!file?.endsWith('.py')) return
      clearTimeout(timer)
      timer = setTimeout(() => {
        const old = service
        if (!old) return
        service = null
        old.once('exit', () => {
          if (!quitting) startBackend(new URL(urlBackend).port).catch(fail)
        })
        stopBackend(old)
      }, 400)
    })
    watch(join(root, 'desktop'), (_, file) => {
      if (['main.cjs', 'preload.cjs', 'server.py'].includes(file) && !quitting) {
        app.relaunch()
        app.quit()
      }
    })
  }
  if (win) await session.defaultSession.setProxy({ mode: 'direct' }).catch(() => {})
  window = new BrowserWindow({
    width: 1350, height: 900, show: false, backgroundColor: '#101625',
    webPreferences: { webviewTag: true, preload: join(__dirname, 'preload.cjs') },
    autoHideMenuBar: !app.isPackaged,
  })
  // 学术网站共享独立登录会话，不能访问应用的预加载脚本和 Node。
  // 安装版每次启动的本地端口可能不同，站点清单按用户保存。
  ipcMain.on('platform-list', (event, list, key) => {
    const file = join(app.getPath('userData'), key === 'rail' ? 'rail.json' : 'platforms.json')
    if (event.senderFrame !== window.webContents.mainFrame) return
    try {
      if (list === undefined) {
        event.returnValue = existsSync(file) ? JSON.parse(readFileSync(file, 'utf8')) : null
      } else {
        writeFileSync(file, JSON.stringify(list))
        event.returnValue = true
      }
    } catch {
      event.returnValue = false
    }
  })
  const sites = session.fromPartition('persist:platforms')
  sites.setPermissionRequestHandler((_, __, respond) => respond(false))
  sites.setPermissionCheckHandler(() => false)
  const web = address => /^https?:\/\//i.test(address)
  window.webContents.on('will-navigate', (event, address) => {
    if (new URL(address).origin !== new URL(url).origin) event.preventDefault()
  })
  window.webContents.on('will-attach-webview', (event, prefs, params) => {
    if (!web(params.src) || params.partition !== 'persist:platforms') return event.preventDefault()
    delete prefs.preload
    Object.assign(prefs, { sandbox: true, contextIsolation: true, nodeIntegration: false,
      webviewTag: false, webSecurity: true, allowRunningInsecureContent: false })
  })
  window.webContents.on('did-attach-webview', (_, guest) => {
    const guard = (event, address) => { if (!web(address)) event.preventDefault() }
    guest.on('will-navigate', guard)
    guest.on('will-redirect', guard)
    guest.setWindowOpenHandler(({ url: address }) => {
      if (web(address)) window.webContents.send('platform-tab', guest.id, address)
      return { action: 'deny' }
    })
  })
  const showTimer = setTimeout(() => {
    if (window && !window.isDestroyed() && !window.isVisible()) {
      window.show()
      window.focus()
    }
  }, 8000)
  window.once('ready-to-show', () => {
    clearTimeout(showTimer)
    if (window && !window.isDestroyed()) {
      window.show()
      window.focus()
    }
  })
  let recoveries = 0
  window.webContents.on('did-fail-load', (_, code, desc, failedUrl, isMainFrame) => {
    diagnostic('Load: ' + code + ' ' + desc)
    if (!isMainFrame || code === -3 || quitting || window.isDestroyed()) return
    if (recoveries++ < 2) {
      setTimeout(() => {
        if (!quitting && window && !window.isDestroyed()) window.loadURL(failedUrl || url).catch(() => {})
      }, 500)
    } else {
      fail(`页面加载失败（${code} ${desc}）`)
    }
  })
  window.webContents.on('render-process-gone', (_, details) => {
    diagnostic('Renderer: ' + JSON.stringify(details))
    if (quitting || window.isDestroyed() || details.reason === 'clean-exit') return
    if (recoveries++ < 2) {
      window.webContents.reload()
    } else if (!software) {
      app.relaunch({ args: [...process.argv.slice(1).filter(arg => arg !== '--paperthread-software'), '--paperthread-software'] })
      app.quit()
    } else {
      fail(`页面渲染异常退出（${details.reason}），请查看 desktop.log`)
    }
  })
  window.webContents.setWindowOpenHandler(({ url: link }) => {
    if (link.startsWith('blob:') || link.startsWith(new URL(url).origin + '/api/pdf/'))
      return { action: 'allow' }
    if (/^https?:/.test(link)) shell.openExternal(link)
    return { action: 'deny' }
  })
  window.on('closed', () => {
    clearTimeout(showTimer)
    app.quit()
  })
  window.loadURL(url).catch(error => {
    if (!quitting && !window.isDestroyed()) fail(error)
  })
}

if (!app.requestSingleInstanceLock()) app.quit()
else {
  app.on('second-instance', () => {
    window?.restore()
    window?.focus()
  })
  app.on('before-quit', () => {
    quitting = true
    clearTimeout(timer)
    stopBackend(service)
    vite?.close()
  })
  app.whenReady().then(launch).catch(fail)
}
