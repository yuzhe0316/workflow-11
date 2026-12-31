'use strict';

// The renderer only speaks to this window's backend. No renderer Node access or generic IPC.
const {app, BrowserWindow, dialog, Menu, session, shell, nativeImage} = require('electron');
const {spawn} = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
const {createInterface} = require('node:readline');

const exeDir = path.dirname(process.execPath);
const portableDb = path.join(exeDir, 'Data', 'workflow.sqlite3');
const userRoot = path.join(process.env.LOCALAPPDATA || app.getPath('appData'), 'Heliu');
const userDb = path.join(userRoot, 'Data', 'workflow.sqlite3');
const choiceFile = path.join(userRoot, 'workspace-choice.json');

// A02: Explicit workspace resolution without silent auto-switching on restart.
function readWorkspaceChoice() {
  try {
    if (!fs.existsSync(choiceFile)) return null;
    const parsed = JSON.parse(fs.readFileSync(choiceFile, 'utf8'));
    if (parsed && typeof parsed.selected === 'string' && fs.existsSync(parsed.selected)) {
      return parsed;
    }
  } catch {}
  return null;
}

function saveWorkspaceChoice(selectedPath, kind) {
  try {
    fs.mkdirSync(path.dirname(choiceFile), {recursive: true});
    const payload = JSON.stringify({selected: selectedPath, kind, chosen_at: new Date().toISOString()}, null, 2);
    const tmp = choiceFile + '.tmp';
    fs.writeFileSync(tmp, payload, 'utf8');
    fs.renameSync(tmp, choiceFile);
  } catch {}
}

function describeDb(dbPath) {
  try {
    const stat = fs.statSync(dbPath);
    const kb = Math.max(1, Math.round(stat.size / 1024));
    const mtime = new Date(stat.mtimeMs).toLocaleString();
    return `${dbPath}\n  大小：${kb} KB  ·  最近修改：${mtime}`;
  } catch {
    return dbPath;
  }
}

let activeDb = userDb;
let activeKind = 'user';
const savedChoice = readWorkspaceChoice();
if (savedChoice) {
  activeDb = savedChoice.selected;
  activeKind = savedChoice.kind || (activeDb.toLowerCase() === portableDb.toLowerCase() ? 'portable' : 'user');
} else {
  const hasPortable = fs.existsSync(portableDb) && fs.statSync(portableDb).size > 0;
  const hasUser = fs.existsSync(userDb) && fs.statSync(userDb).size > 0;
  if (hasPortable && !hasUser) {
    activeDb = portableDb;
    activeKind = 'portable';
  } else {
    activeDb = userDb;
    activeKind = 'user';
  }
}

function getProjectsDir() { return path.dirname(activeDb); }
const profile = path.join(activeKind === 'portable' ? exeDir : userRoot, 'Profile');
// Keep this in sync with install_desktop.ps1. The legacy ID was registered as Electron.
const appId = 'cn.heliu.Workbench.Desktop';
app.setName('合流');
app.setAppUserModelId(appId);
fs.mkdirSync(profile, {recursive: true});
app.setPath('userData', profile);
app.setPath('sessionData', profile);

// A04: Redact credentials & personal paths from backend stderr crash summaries.
function sanitizeCrashSummary(raw) {
  const text = String(raw || '').trim();
  if (!text) return '本机服务意外中断，已触发原地重连恢复。';
  return text
    .replace(/(?:sk-[A-Za-z0-9_-]{12,}|Bearer\s+[A-Za-z0-9._-]{12,}|api[_-]?key\s*[:=]\s*[^\s,;]+|[a-f0-9]{48,})/gi, '[已脱敏凭据]')
    .replace(/[A-Za-z]:\\[^\s"'<>|]+/g, '[本机路径]')
    .replace(/\/(?:Users|home)\/[^\s"'<>|]+/g, '[本机路径]')
    .split(/\r?\n/).map(s => s.trim()).filter(Boolean).slice(-4).join(' | ')
    .slice(0, 400);
}

function writeCrashSummary(exitCode, rawStderr, route) {
  try {
    const dir = getProjectsDir();
    fs.mkdirSync(dir, {recursive: true});
    const record = {
      occurred_at: new Date().toISOString(),
      exit_code: exitCode,
      summary: sanitizeCrashSummary(rawStderr),
      route: String(route || '').slice(0, 240),
      acknowledged: false,
    };
    fs.writeFileSync(path.join(dir, 'last-crash.json'), JSON.stringify(record, null, 2), 'utf8');
  } catch {}
}

let win, child, origin, currentToken = '', stopping = false, reconnecting = false, reconnectCount = 0;

function foreground() {
  if (!win || win.isDestroyed()) return;
  if (win.isMinimized()) win.restore();
  win.show();
  win.focus();
}

function openView(view) {
  if (!win || win.isDestroyed() || !origin) return;
  win.loadURL(origin + (view === 'kernel' ? '/kernel' : '/#' + view)).catch(() => {});
}

function menus() {
  const view = (label, name, accelerator) => ({label, accelerator, click: () => openView(name)});
  const zoom = (step) => {
    if (!win) return;
    const page = win.webContents;
    page.setZoomLevel(step === 0 ? 0 : Math.max(-2, Math.min(3, page.getZoomLevel() + step)));
  };
  const menu = Menu.buildFromTemplate([
    {label: '工作台', submenu: [
      view('项目首页', 'home', 'Ctrl+Shift+H'), {type: 'separator'},
      view('协作台', 'team', 'Ctrl+1'), view('任务网络', 'dag', 'Ctrl+2'), view('执行详情', 'workflow', 'Ctrl+3'),
      view('交付中心', 'delivery', 'Ctrl+4'), {type: 'separator'},
      view('编排内核验证', 'kernel', 'Ctrl+Shift+K'),
      {label: '打开本机项目目录', click: () => shell.openPath(getProjectsDir())},
      {label: '退出合流', accelerator: 'Alt+F4', click: () => app.quit()}]},
    {label: '编辑', submenu: [
      {label: '撤销', role: 'undo'}, {label: '重做', role: 'redo'}, {type: 'separator'},
      {label: '剪切', role: 'cut'}, {label: '复制', role: 'copy'}, {label: '粘贴', role: 'paste'}, {label: '全选', role: 'selectAll'}]},
    {label: '设置', submenu: [
      view('设置 · API 服务', 'services', 'Ctrl+,'), view('Agent 接入', 'agents', 'Ctrl+Shift+A'),
      view('角色与小组', 'roles'), view('MCP 工具', 'mcp'), view('通用', 'general'), view('外观', 'appearance'),
      view('通知', 'alerts'), view('快捷键', 'shortcuts'), view('项目管理', 'archives')]},
    {label: '显示', submenu: [
      {label: '刷新', role: 'reload', accelerator: 'F5'}, {label: '放大', accelerator: 'Ctrl+=', click: () => zoom(0.5)},
      {label: '缩小', accelerator: 'Ctrl+-', click: () => zoom(-0.5)},
      {label: '实际大小', accelerator: 'Ctrl+0', click: () => zoom(0)},
      {label: '全屏', role: 'togglefullscreen', accelerator: 'F11'}]}
  ]);
  Menu.setApplicationMenu(menu);
}

function resolveConflictBeforeLaunch() {
  if (readWorkspaceChoice()) return;
  const samePath = portableDb.toLowerCase() === userDb.toLowerCase();
  if (samePath) return;
  const hasPortable = fs.existsSync(portableDb) && fs.statSync(portableDb).size > 0;
  const hasUser = fs.existsSync(userDb) && fs.statSync(userDb).size > 0;
  if (!hasPortable || !hasUser) return;
  const choice = dialog.showMessageBoxSync({
    type: 'question',
    title: '合流 · 选择工作区项目库',
    message: '检测到程序目录与用户目录均存在项目库，请选择本次使用的工作区（确认后重启不会自动切库）：',
    detail: `1. 用户目录工作区（默认）：\n${describeDb(userDb)}\n\n2. 程序目录工作区（便携）：\n${describeDb(portableDb)}`,
    buttons: ['使用用户目录工作区', '使用程序目录工作区'],
    defaultId: 0,
    cancelId: 0,
    noLink: true,
  });
  if (choice === 1) {
    activeDb = portableDb;
    activeKind = 'portable';
  } else {
    activeDb = userDb;
    activeKind = 'user';
  }
  saveWorkspaceChoice(activeDb, activeKind);
}

function captureCurrentRoute() {
  try {
    if (!win || win.isDestroyed()) return '/#home';
    const current = new URL(win.webContents.getURL());
    return (current.pathname || '/') + (current.search || '') + (current.hash || '#home');
  } catch {
    return '/#home';
  }
}

async function recoverInPlace(exitCode, rawStderr) {
  if (reconnecting || stopping) return;
  reconnecting = true;
  const savedRoute = captureCurrentRoute();
  writeCrashSummary(exitCode, rawStderr, savedRoute);
  if (reconnectCount >= 3) {
    reconnecting = false;
    dialog.showErrorBox('合流', '本机服务多次异常退出，已保留脱敏错误摘要，请稍后重新打开合流。');
    app.quit();
    return;
  }
  reconnectCount += 1;
  await new Promise(resolve => setTimeout(resolve, 600));
  try {
    const server = await launchBackend();
    if (stopping) return;
    origin = 'http://127.0.0.1:' + server.port;
    currentToken = server.token;
    reconnecting = false;
    if (win && !win.isDestroyed()) {
      await win.loadURL(origin + savedRoute);
      foreground();
    }
  } catch (err) {
    reconnecting = false;
    if (!stopping) {
      dialog.showErrorBox('合流恢复失败', err.message || '无法重连本机服务，请重新打开合流。');
      app.quit();
    }
  }
}

function launchBackend() {
  const runtime = path.join(process.resourcesPath, 'python');
  const backend = path.join(__dirname, 'backend');
  const env = {...process.env};
  for (const key of Object.keys(env)) {
    if (/^(PYTHON|ELECTRON_RUN_AS_NODE$|NODE_OPTIONS$|NODE_PATH$)/i.test(key)) delete env[key];
  }
  Object.assign(env, {
    PYTHONHOME: runtime,
    PYTHONUTF8: '1',
    PYTHONNOUSERSITE: '1',
    PYTHONDONTWRITEBYTECODE: '1',
    HELIU_PORTABLE_DB: portableDb,
    HELIU_USER_DB: userDb,
    HELIU_WORKSPACE_CHOICE: choiceFile,
  });
  const projectsDir = getProjectsDir();
  fs.mkdirSync(projectsDir, {recursive: true});
  const dbArgs = ['--db', activeDb];
  return new Promise((resolve, reject) => {
    child = spawn(
      path.join(runtime, 'python.exe'),
      ['-X', 'utf8', 'app.py', '--desktop', '--port', '18767', '--provider', 'auto', ...dbArgs],
      {cwd: backend, windowsHide: true, stdio: ['pipe', 'pipe', 'pipe'], env}
    );
    const timeout = setTimeout(() => reject(new Error('启动超时，请检查数据目录是否可以访问。')), 60000);
    const reader = createInterface({input: child.stdout});
    const stderrTail = [];
    const errReader = createInterface({input: child.stderr});
    errReader.on('line', line => {
      stderrTail.push(line);
      if (stderrTail.length > 20) stderrTail.shift();
    });
    let ready = false;
    child.stdin.on('error', () => {});
    child.once('error', () => {
      clearTimeout(timeout);
      child = null;
      reject(new Error('无法启动内置服务，请确认已完整解压应用。'));
    });
    child.once('exit', (code) => {
      clearTimeout(timeout);
      child = null;
      if (stopping) return app.quit();
      if (!ready) return reject(new Error('本机服务启动失败，请检查是否有其他窗口占用项目目录。'));
      // A04: In-place recovery — persist sanitized crash summary and reconnect to the same project/node.
      recoverInPlace(code, stderrTail.join('\n'));
    });
    reader.on('line', line => {
      if (ready || !line.startsWith('{')) return;
      let result;
      try { result = JSON.parse(line); } catch { return; }
      if (result.error === 'workspace_in_use') {
        clearTimeout(timeout);
        reject(new Error('当前工作区已被占用。请先退出网页调试服务或等待上次关闭完成，然后重新打开合流。'));
        return;
      }
      if (!Number.isInteger(result.port) || result.port < 1 || result.port > 65535 || !/^[a-f0-9]{64}$/.test(result.token)) return;
      ready = true;
      clearTimeout(timeout);
      resolve(result);
    });
  });
}

async function run() {
  resolveConflictBeforeLaunch();
  const server = await launchBackend();
  if (stopping) return;
  origin = 'http://127.0.0.1:' + server.port;
  currentToken = server.token;
  const own = url => { try { return new URL(url).origin === origin; } catch { return false; } };
  const local = session.defaultSession;
  // Only the local workbench can request notification access. All other
  // renderer permissions remain disabled, including for external origins.
  const notifications = (wc, perm, url) => perm === 'notifications' && win && wc === win.webContents && own(wc.getURL()) && own(url);
  local.setPermissionRequestHandler((wc, perm, reply, details) => {
    reply(Boolean(notifications(wc, perm, details.requestingUrl || wc?.getURL())));
  });
  local.setPermissionCheckHandler((wc, perm, url) => Boolean(notifications(wc, perm, url)));
  local.webRequest.onBeforeSendHeaders({urls: ['http://127.0.0.1/*']}, (req, reply) => {
    if (own(req.url) && currentToken) req.requestHeaders['X-Heliu-Desktop'] = currentToken;
    reply({requestHeaders: req.requestHeaders});
  });
  menus();
  const iconFile = path.join(__dirname, 'heliu.ico');
  const windowIcon = nativeImage.createFromPath(path.join(__dirname, 'backend', 'frontend', 'heliu.png'));
  win = new BrowserWindow({
    title: '合流', width: 1480, height: 940, minWidth: 1048, minHeight: 690,
    backgroundColor: '#fafafa', icon: windowIcon.isEmpty() ? iconFile : windowIcon,
    show: false, autoHideMenuBar: true,
    webPreferences: {
      nodeIntegration: false, contextIsolation: true, sandbox: true, webSecurity: true,
      webviewTag: false, devTools: false, spellcheck: false
    }
  });
  if (process.platform === 'win32') {
    // Bind pinned and running windows to the same identity as the installed shortcut.
    win.setAppDetails({
      appId, appIconPath: iconFile, appIconIndex: 0,
      relaunchCommand: '"' + process.execPath + '"', relaunchDisplayName: app.getName()
    });
  }
  win.webContents.on('will-navigate', (event, url) => { if (!own(url)) event.preventDefault(); });
  win.webContents.on('will-redirect', (event, url) => { if (!own(url)) event.preventDefault(); });
  win.webContents.setWindowOpenHandler(({url}) => {
    try {
      const target = new URL(url);
      if (own(url)) win.loadURL(url).catch(() => {});
      else if (target.protocol === 'https:' && !target.username && !target.password) shell.openExternal(target.href).catch(() => {});
    } catch {}
    return {action: 'deny'};
  });
  win.on('closed', () => { win = null; });
  win.once('ready-to-show', () => {
    if (process.platform === 'win32' && !windowIcon.isEmpty()) win.setIcon(windowIcon);
    foreground();
  });
  await win.loadURL(origin + '/#home');
  foreground();
}

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', foreground);
  app.on('window-all-closed', () => app.quit());
  app.on('will-quit', event => {
    stopping = true;
    if (child) {
      event.preventDefault();
      child.stdin.end();
    }
  });
  app.whenReady().then(run).catch(error => {
    if (!stopping) dialog.showErrorBox('合流启动失败', error.message);
    app.quit();
  });
}
