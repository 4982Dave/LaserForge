// Electron-Hülle: startet das Python-Backend und zeigt die Oberfläche an.
const { app, BrowserWindow, ipcMain, dialog } = require("electron");
const { spawn } = require("child_process");
const http = require("http");
const path = require("path");

const ROOT = path.join(__dirname, "..");
const PORT = process.env.LASERFORGE_PORT || 8765;
const URL = `http://127.0.0.1:${PORT}/`;
let backend = null;

const ping = () => new Promise((res) => {
  http.get(URL + "api/health", (r) => { r.resume(); res(r.statusCode === 200); }).on("error", () => res(false));
});

async function startBackend() {
  if (await ping()) return; // läuft schon (z. B. im Entwicklungsmodus)
  const py = path.join(ROOT, ".venv", "Scripts", "python.exe");
  backend = spawn(py, ["-m", "backend.main"], { cwd: ROOT, env: { ...process.env, LASERFORGE_PORT: String(PORT) }, windowsHide: true });
  backend.stderr.on("data", (d) => console.error("[backend]", d.toString()));
  for (let i = 0; i < 80; i++) { if (await ping()) return; await new Promise((r) => setTimeout(r, 250)); }
  throw new Error("Backend startet nicht.");
}

ipcMain.handle("save-dialog", async (_e, { defaultName, ext }) => {
  const r = await dialog.showSaveDialog({
    defaultPath: defaultName,
    filters: [{ name: ext === "png" ? "PNG-Bild" : "TIFF-Bild", extensions: [ext] }],
  });
  return r.canceled ? "" : r.filePath;
});

async function createWindow() {
  await startBackend();
  const win = new BrowserWindow({
    width: 1480, height: 920, minWidth: 1100, minHeight: 700, backgroundColor: "#0d0f13", title: "LaserForge",
    autoHideMenuBar: true,
    webPreferences: { preload: path.join(__dirname, "preload.js"), contextIsolation: true },
  });
  win.loadURL(URL);
}

app.whenReady().then(createWindow).catch((e) => { dialog.showErrorBox("LaserForge", String(e)); app.quit(); });
app.on("window-all-closed", () => { if (backend) backend.kill(); app.quit(); });
app.on("before-quit", () => { if (backend) backend.kill(); });
