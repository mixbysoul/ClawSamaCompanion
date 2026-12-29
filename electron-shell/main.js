const { app, BrowserWindow, ipcMain, screen } = require('electron');
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');

const COMPANION_DIR = path.resolve(__dirname, '..');
const DIST_DIR = path.join(COMPANION_DIR, 'claw-sama', 'app', 'dist');
const WINDOW_STATE_PATH = path.join(COMPANION_DIR, 'claw_sama_window_state.json');
const STATIC_PORT = Number(process.env.CLAW_SAMA_STATIC_PORT || 18790);

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'application/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.svg': 'image/svg+xml',
  '.ico': 'image/x-icon',
  '.mp3': 'audio/mpeg',
  '.wav': 'audio/wav',
  '.wasm': 'application/wasm',
  '.vrm': 'application/octet-stream',
  '.vrma': 'application/octet-stream',
  '.vmd': 'application/octet-stream',
  '.fbx': 'application/octet-stream',
};

let mainWin = null;
let staticServer = null;
let saveTimer = null;

function clampToVisibleMonitors(state) {
  const minW = 260;
  const minH = 320;
  let w = Math.max(minW, Number(state.width) || 450);
  let h = Math.max(minH, Number(state.height) || 600);
  let x = Number.isFinite(Number(state.x)) ? Number(state.x) : 100;
  let y = Number.isFinite(Number(state.y)) ? Number(state.y) : 100;

  const displays = screen.getAllDisplays();
  let best = screen.getPrimaryDisplay();
  let bestArea = -1;
  for (const d of displays) {
    const wa = d.workArea;
    const ix = Math.max(0, Math.min(x + w, wa.x + wa.width) - Math.max(x, wa.x));
    const iy = Math.max(0, Math.min(y + h, wa.y + wa.height) - Math.max(y, wa.y));
    const area = ix * iy;
    if (area > bestArea) {
      bestArea = area;
      best = d;
    }
  }
  const wa = best.workArea;
  w = Math.min(w, wa.width);
  h = Math.min(h, wa.height);
  if (x < wa.x) x = wa.x;
  if (y < wa.y) y = wa.y;
  if (x + w > wa.x + wa.width) x = Math.max(wa.x, wa.x + wa.width - w);
  if (y + h > wa.y + wa.height) y = Math.max(wa.y, wa.y + wa.height - h);
  return { x: Math.round(x), y: Math.round(y), width: Math.round(w), height: Math.round(h) };
}

function loadWindowState() {
  try {
    if (!fs.existsSync(WINDOW_STATE_PATH)) return clampToVisibleMonitors({ x: 4640, y: 760, width: 450, height: 600 });
    const parsed = JSON.parse(fs.readFileSync(WINDOW_STATE_PATH, 'utf-8'));
    return clampToVisibleMonitors(parsed);
  } catch {
    return clampToVisibleMonitors({ x: 4640, y: 760, width: 450, height: 600 });
  }
}

function saveWindowStateNow() {
  if (!mainWin || mainWin.isDestroyed()) return;
  if (mainWin.isMinimized() || mainWin.isMaximized()) return;
  const b = mainWin.getBounds();
  if (b.width < 260 || b.height < 320) return;
  const payload = {
    x: b.x,
    y: b.y,
    width: b.width,
    height: b.height,
    updated_at: new Date().toISOString(),
  };
  try {
    const tmp = WINDOW_STATE_PATH + '.tmp';
    fs.writeFileSync(tmp, JSON.stringify(payload, null, 2) + '\n', 'utf-8');
    fs.renameSync(tmp, WINDOW_STATE_PATH);
  } catch { /* ignore */ }
}

function scheduleSaveWindowState() {
  if (saveTimer) clearTimeout(saveTimer);
  saveTimer = setTimeout(() => {
    saveTimer = null;
    saveWindowStateNow();
  }, 250);
}

function startStaticServer() {
  return new Promise((resolve, reject) => {
    staticServer = http.createServer((req, res) => {
      const urlPath = decodeURIComponent((req.url || '/').split('?')[0]);
      let filePath = path.join(DIST_DIR, urlPath === '/' ? 'index.html' : urlPath);
      if (!filePath.startsWith(DIST_DIR)) {
        res.writeHead(403);
        res.end('Forbidden');
        return;
      }
      if (!fs.existsSync(filePath) || fs.statSync(filePath).isDirectory()) {
        filePath = path.join(DIST_DIR, 'index.html');
      }
      const ext = path.extname(filePath).toLowerCase();
      res.writeHead(200, {
        'Content-Type': MIME[ext] || 'application/octet-stream',
        'Access-Control-Allow-Origin': '*',
        'Cache-Control': ext === '.html' ? 'no-cache' : 'public, max-age=3600',
      });
      fs.createReadStream(filePath).pipe(res);
    });
    staticServer.on('error', (err) => {
      if (err.code === 'EADDRINUSE') {
        resolve(); // Already served (e.g. vite preview)
      } else {
        reject(err);
      }
    });
    staticServer.listen(STATIC_PORT, '127.0.0.1', () => resolve());
  });
}

// Single-instance lock
const gotLock = app.requestSingleInstanceLock();
if (!gotLock) {
  app.quit();
} else {
  app.commandLine.appendSwitch('autoplay-policy', 'no-user-gesture-required');

  app.on('second-instance', () => {
    if (mainWin) {
      if (!mainWin.isVisible()) mainWin.show();
      if (mainWin.isMinimized()) mainWin.restore();
      mainWin.focus();
    }
  });

  app.whenReady().then(async () => {
    await startStaticServer();
    const bounds = loadWindowState();

    mainWin = new BrowserWindow({
      title: 'ClawSamaCompanion by SoUL ver 1.0',
      x: bounds.x,
      y: bounds.y,
      width: bounds.width,
      height: bounds.height,
      minWidth: 260,
      minHeight: 320,
      frame: false,
      transparent: true,
      alwaysOnTop: true,
      resizable: true,
      hasShadow: false,
      skipTaskbar: false,
      backgroundColor: '#00000000',
      icon: path.join(COMPANION_DIR, 'dist', 'ClawSamaCompanion', 'claw-sama.ico'),
      webPreferences: {
        preload: path.join(__dirname, 'preload.js'),
        contextIsolation: true,
        nodeIntegration: false,
        backgroundThrottling: false,
      },
    });

    mainWin.setAlwaysOnTop(true, 'screen-saver');
    mainWin.on('move', scheduleSaveWindowState);
    mainWin.on('resize', scheduleSaveWindowState);
    mainWin.on('close', saveWindowStateNow);

    // Optional CDP remote debugging is automatically supported via CLI switch
    await mainWin.loadURL(`http://127.0.0.1:${STATIC_PORT}/`);
    if (mainWin.isMinimized()) mainWin.restore();
    mainWin.show();
  });

  ipcMain.handle('win:setAlwaysOnTop', (_, flag) => {
    if (!mainWin) return false;
    mainWin.setAlwaysOnTop(!!flag, flag ? 'screen-saver' : 'normal');
    return !!flag;
  });
  ipcMain.handle('win:hide', () => {
    if (mainWin) mainWin.hide();
  });
  ipcMain.handle('win:show', () => {
    if (mainWin) {
      mainWin.show();
      mainWin.focus();
    }
  });
  ipcMain.on('win:moveBy', (_, dx, dy) => {
    if (!mainWin) return;
    const b = mainWin.getBounds();
    mainWin.setBounds({ x: b.x + Math.round(dx), y: b.y + Math.round(dy), width: b.width, height: b.height });
  });
  ipcMain.on('win:resizeBy', (_, dir, dx, dy) => {
    if (!mainWin) return;
    const b = mainWin.getBounds();
    let { x, y, width, height } = b;
    const rdx = Math.round(dx);
    const rdy = Math.round(dy);
    if (dir.includes('East')) width = Math.max(260, width + rdx);
    if (dir.includes('South')) height = Math.max(320, height + rdy);
    if (dir.includes('West')) {
      const nw = Math.max(260, width - rdx);
      x += width - nw;
      width = nw;
    }
    if (dir.includes('North')) {
      const nh = Math.max(320, height - rdy);
      y += height - nh;
      height = nh;
    }
    mainWin.setBounds({ x, y, width, height });
  });

  app.on('window-all-closed', () => {
    saveWindowStateNow();
    if (staticServer) {
      try { staticServer.close(); } catch { }
    }
    app.quit();
  });
}
