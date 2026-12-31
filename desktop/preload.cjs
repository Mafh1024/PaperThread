const { contextBridge, ipcRenderer } = require('electron')

// 本地主窗口只暴露平台导航、侧栏顺序和偏好设置。
contextBridge.exposeInMainWorld('platformTabs', {
  load: () => ipcRenderer.sendSync('platform-list'),
  save: list => ipcRenderer.sendSync('platform-list', list),
  loadRail: () => ipcRenderer.sendSync('platform-list', undefined, 'rail'),
  saveRail: names => ipcRenderer.sendSync('platform-list', names, 'rail'),
  loadPreferences: () => ipcRenderer.sendSync('platform-list', undefined, 'preferences'),
  savePreferences: prefs => ipcRenderer.sendSync('platform-list', prefs, 'preferences'),
  listen(callback) {
    const receive = (_, id, address) => callback(id, address)
    ipcRenderer.on('platform-tab', receive)
    return () => ipcRenderer.off('platform-tab', receive)
  },
})
