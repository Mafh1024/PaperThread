const { app, BrowserWindow, dialog, shell } = require('electron')
const { spawn, spawnSync } = require('node:child_process')
const { watch } = require('node:fs')
const { join } = require('node:path')
const { createInterface } = require('node:readline')
const { setTimeout: delay } = require('node:timers/promises')

const dev = !app.isPackaged
const win = process.platform === 'win32'
const root = app.getAppPath()
let window, service, vite, timer
let quitting = false

function fail(error) {
  if (quitting) return
  console.error(error)
  dialog.showErrorBox('PaperThread 启动失败', String(error))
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

async function launch() {
  const urlBackend = await startBackend()
  let url = urlBackend
  if (!url) return
  if (dev) {
    const { createServer } = await import('vite')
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
    watch(__dirname, (_, file) => {
      if (['main.cjs', 'server.py'].includes(file) && !quitting) {
        app.relaunch()
        app.quit()
      }
    })
  }
  window = new BrowserWindow({ width: 1350, height: 900, autoHideMenuBar: true })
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
