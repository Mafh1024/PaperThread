const { contextBridge, ipcRenderer } = require('electron')

// 只把新标签页请求传给本地界面。
contextBridge.exposeInMainWorld('platformTabs', {
  load: () => ipcRenderer.sendSync('platform-list'),
  save: list => ipcRenderer.sendSync('platform-list', list),
  loadRail: () => ipcRenderer.sendSync('platform-list', undefined, 'rail'),
  saveRail: names => ipcRenderer.sendSync('platform-list', names, 'rail'),
  listen(callback) {
    const receive = (_, id, address) => callback(id, address)
    ipcRenderer.on('platform-tab', receive)
    return () => ipcRenderer.off('platform-tab', receive)
  },
})
