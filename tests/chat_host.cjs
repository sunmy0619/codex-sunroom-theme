// Standalone offline desktop for the installed theme. No client preload or accounts.
const {app, BrowserWindow, protocol, session} = require('electron');
const fs = require('node:fs');
const path = require('node:path');
const html = fs.readFileSync(path.join(__dirname, 'chat_fixture.html'));
const windows = [];
protocol.registerSchemesAsPrivileged([{scheme: 'app', privileges: {standard: true, secure: true}}]);
app.whenReady().then(async () => {
  session.defaultSession.webRequest.onBeforeRequest({urls: ['http://*/*', 'https://*/*', 'ws://*/*', 'wss://*/*']},
    (_, done) => done({cancel: true}));
  protocol.handle('app', req => new URL(req.url).hostname === '-'
    ? new Response(html, {headers: {'Content-Type': 'text/html; charset=utf-8'}})
    : new Response('', {status: 404}));
  for (const role of ['secondary', 'primary']) {
    const win = new BrowserWindow({
      width: 1180, height: 760, useContentSize: true, show: process.platform === 'darwin',
      webPreferences: {contextIsolation: true, sandbox: true, nodeIntegration: false, backgroundThrottling: false}
    });
    windows.push(win);
    win.webContents.setWindowOpenHandler(() => ({action: 'deny'}));
    win.webContents.on('will-navigate', event => event.preventDefault());
    win.webContents.on('console-message', details => {
      if (details.level === 'error') app.exit(2);
    });
    await win.loadURL('app://-/fixture?window=' + role);
  }
}).catch(() => app.exit(1));
app.on('window-all-closed', () => app.quit());
