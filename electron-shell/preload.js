const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('electronWindow', {
  setAlwaysOnTop: (flag) => ipcRenderer.invoke('win:setAlwaysOnTop', !!flag),
  hide: () => ipcRenderer.invoke('win:hide'),
  show: () => ipcRenderer.invoke('win:show'),
  moveBy: (dx, dy) => ipcRenderer.send('win:moveBy', dx, dy),
  resizeBy: (dir, dx, dy) => ipcRenderer.send('win:resizeBy', dir, dx, dy),
});
