const { contextBridge, ipcRenderer } = require("electron");
contextBridge.exposeInMainWorld("laserforge", {
  saveDialog: (opts) => ipcRenderer.invoke("save-dialog", opts),
});
