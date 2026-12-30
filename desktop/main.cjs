const { app, BrowserWindow, dialog, shell, Menu } = require('electron')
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
}
let window, service, vite, timer
let quitting = false

function fail(error) {
  if (quitting) return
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
  child.stderr.on('data', data => { errors = (errors + data).slice(-1800) })
  child.on('error', fail)
  child.on('exit', () => {
    if (service === child) fail(errors || 'Python 服务已退出，请检查依赖')
  })
  const lines = createInterface({ input: child.stdout })
  for await (const line of lines) {
    if (!/^\d+$/.test(line)) continue
    const api = 'http://127.0.0.1:' + line
    for (let i = 0; i < 150; i++) {
      if (quitting) return
      if (await fetch(api + '/openapi.json').then(r => r.ok).catch(() => false)) return api
      await delay(100)
    }
    throw Error('后端启动超时')
  }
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
  const urlBackend = await startBackend()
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
      if (['main.cjs', 'server.py'].includes(file) && !quitting) {
        app.relaunch()
        app.quit()
      }
    })
  }
  window = new BrowserWindow({ width: 1350, height: 900, autoHideMenuBar: !app.isPackaged })
  window.webContents.on('render-process-gone', (_, details) => {
    diagnostic('Renderer: ' + JSON.stringify(details))
    if (quitting) return
    if (!software) {
      app.relaunch({ args: [...process.argv.slice(1).filter(arg => arg !== '--paperthread-software'), '--paperthread-software'] })
      app.quit()
    } else {
      fail('页面进程已退出，请查看 desktop.log')
    }
  })
  window.webContents.on('did-fail-load', (_, code, description) => diagnostic('Load: ' + code + ' ' + description))
  window.webContents.setWindowOpenHandler(({ url: link }) => {
    if (link.startsWith('blob:') || link.startsWith(new URL(url).origin + '/api/pdf/'))
      return { action: 'allow' }
    if (/^https?:/.test(link)) shell.openExternal(link)
    return { action: 'deny' }
  })
  window.on('closed', () => app.quit())
  await window.loadURL(url)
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
