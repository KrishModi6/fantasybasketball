// Courtside desktop shell (macOS + Windows).
//
// Loads the same React build as the website from a privileged app:// scheme, so client-side
// routing works and the code is identical across platforms.
//
// Release builds carry the Courtside engine (server/engine.py, built with PyInstaller) and start
// it on 127.0.0.1 with the league database in the user's app-data folder: nothing to install or
// host. Without a bundled engine (development), the app talks to COURTSIDE_SERVER or localhost.
//
// Installed builds keep themselves up to date from the GitHub releases (see setupUpdates, and
// mac-update.js for how a Mac installs them). The Microsoft Store updates the copies it installs.
//
// The window has no system title bar: each page's top bar is the title bar (see createWindow).

const { app, BrowserWindow, Menu, dialog, ipcMain, net, powerMonitor, protocol, shell } = require("electron");
const { spawn } = require("node:child_process");
const crypto = require("node:crypto");
const fs = require("node:fs");
const netSocket = require("node:net");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const macUpdate = require("./mac-update");
const { storeDataDir, canImport, isOpen, clearImport, importData } = require("./store-data");

const SCHEME = "app";
const HOST = "fbb";
const WEB_ROOT = path.join(__dirname, "web-dist");
const ENGINE_NAME = process.platform === "win32" ? "courtside-engine.exe" : "courtside-engine";
const ENGINE_START_TIMEOUT_MS = 90_000;
const RELEASES_URL = "https://github.com/KrishModi6/fantasybasketball/releases/latest";
const PRIVACY_URL = "https://github.com/KrishModi6/fantasybasketball/blob/main/docs/PRIVACY.md";
// The newest release's version file, the one electron-updater reads (see latestVersion).
const FEED_URL = `${RELEASES_URL}/download/${process.platform === "darwin" ? "latest-mac.yml" : "latest.yml"}`;
// A check is two small requests to GitHub, so new versions show up within minutes of being published.
const UPDATE_CHECK_INTERVAL_MS = 15 * 60 * 1000;
// Windows: electron-updater downloads and installs updates. Mac: electron-updater only finds them,
// because it can only install updates signed by a registered Apple developer; mac-update.js downloads
// and installs them instead, so nobody has to clear a browser download's flag in Terminal.
const UPDATER_INSTALLS = process.platform === "win32";
const MAC_SELF_UPDATE = process.platform === "darwin";
// Installed from the Microsoft Store, whose rules and read-only app folder leave updates to the Store.
const STORE = Boolean(process.windowsStore);
const STORE_UPDATES_URL = "ms-windows-store://downloadsandupdates";
// Each page's top bar (--topbar in web/src/styles.css) stands in for the title bar. Windows and Linux draw
// the minimize, maximize and close buttons over its right end in these colors, which follow the app's theme.
const TOPBAR_HEIGHT = 40;
const THEMES = {
  dark: { background: "#0F1115", bar: "#151920", text: "#D7DCE2", muted: "#8B949E", track: "#1B2028" },
  light: { background: "#F3F4F6", bar: "#FFFFFF", text: "#1F2328", muted: "#59636E", track: "#E8EBEF" },
};

protocol.registerSchemesAsPrivileged([
  { scheme: SCHEME, privileges: { standard: true, secure: true, supportFetchAPI: true, corsEnabled: true } },
]);

let engine = null; // { child, url }
let quitting = false;
let updater = null; // { check, install, downloaded, failed } once auto-update is running
// False on a Mac that can't replace its own app (see macUpdate.installProblem): it offers the download page.
let canInstallUpdates = UPDATER_INSTALLS || MAC_SELF_UPDATE;
let macStaged = null; // the downloaded Courtside.app, once a Mac update is ready
let relaunchAfterUpdate = false; // reopen Courtside once the Mac update is swapped in
let installing = false; // Update now was clicked: later clicks (popup, version label, menu) do nothing
let installWhenReady = false; // a newer release turned up at Update now: install it once it's downloaded
// What the app shows: idle | checking | current | downloading | ready (to install) | available (to download) | error
let update = { status: "idle" };
let theme = "dark"; // the app's last theme (savedTheme), so a new window opens in the right colors

// The theme is the web app's to choose (it keeps it in localStorage); the shell remembers the last one.
const themeFile = () => path.join(app.getPath("userData"), "window-theme");
function savedTheme() {
  try {
    return fs.readFileSync(themeFile(), "utf8").trim() === "light" ? "light" : "dark";
  } catch {
    return "dark";
  }
}

// Where a Mac update is downloaded to and waits until Courtside quits.
const macUpdateDir = () => path.join(app.getPath("cache"), "courtside-mac-update");

const engineRunning = () => Boolean(engine) && engine.child.exitCode === null && engine.child.signalCode === null;

/** Stops the engine and waits (briefly) until it has exited and released its files. */
function stopEngine() {
  if (!engineRunning()) return Promise.resolve();
  return new Promise((resolve) => {
    const timer = setTimeout(resolve, 5000);
    engine.child.once("exit", () => {
      clearTimeout(timer);
      resolve();
    });
    engine.child.kill();
  });
}

function engineExecutable() {
  if (process.env.COURTSIDE_SERVER) return null; // explicitly pointed at a server
  const candidates = app.isPackaged
    ? [path.join(process.resourcesPath, "engine", ENGINE_NAME)]
    : [path.join(__dirname, "..", "server", "dist", "courtside-engine", ENGINE_NAME)];
  return candidates.find((p) => fs.existsSync(p)) ?? null;
}

// The AI proxy address and client token are written by the release workflow (never committed).
function aiConfig() {
  try {
    const cfg = JSON.parse(fs.readFileSync(path.join(__dirname, "ai-config.json"), "utf8"));
    return typeof cfg.url === "string" && typeof cfg.token === "string" ? cfg : null;
  } catch {
    return null;
  }
}

function persistentSecret(dir) {
  const file = path.join(dir, "engine-secret");
  try {
    const existing = fs.readFileSync(file, "utf8").trim();
    if (existing.length >= 32) return existing;
  } catch {
    /* first run */
  }
  const secret = crypto.randomBytes(48).toString("base64url");
  fs.writeFileSync(file, secret, { mode: 0o600 });
  return secret;
}

function freePort() {
  return new Promise((resolve, reject) => {
    const srv = netSocket.createServer();
    srv.unref();
    srv.on("error", reject);
    srv.listen(0, "127.0.0.1", () => {
      const { port } = srv.address();
      srv.close(() => resolve(port));
    });
  });
}

async function startEngine(exe) {
  const data = app.getPath("userData");
  const logs = path.join(data, "logs");
  fs.mkdirSync(logs, { recursive: true });
  const logFile = path.join(logs, "engine.log");
  if (fs.existsSync(logFile)) fs.renameSync(logFile, path.join(logs, "engine.previous.log"));
  const log = fs.createWriteStream(logFile);

  const port = await freePort();
  const ai = aiConfig();
  const env = {
    ...process.env,
    FBB_DATABASE_URL: `sqlite:///${path.join(data, "courtside.db").replace(/\\/g, "/")}`,
    FBB_SECRET_KEY: persistentSecret(data),
    FBB_CACHE_DIR: path.join(data, "engine-cache"), // not "cache": Electron owns Cache (same folder on Windows)
    FBB_LOCAL_MODE: "true",
    FBB_CORS_ORIGINS: `${SCHEME}://${HOST}`,
    FBB_RETRAIN_ENABLED: "false",
    ...(ai ? { FBB_AI_PROXY_URL: ai.url, FBB_AI_PROXY_TOKEN: ai.token } : {}),
  };
  const child = spawn(exe, ["--port", String(port)], { env, windowsHide: true, stdio: ["ignore", "pipe", "pipe"] });
  child.stdout.pipe(log);
  child.stderr.pipe(log);
  const url = `http://127.0.0.1:${port}`;
  engine = { child, url, logFile };

  const exited = new Promise((resolve) => child.once("exit", (code) => resolve(code)));
  const deadline = Date.now() + ENGINE_START_TIMEOUT_MS;
  while (Date.now() < deadline) {
    const early = await Promise.race([exited, new Promise((r) => setTimeout(() => r(undefined), 250))]);
    if (early !== undefined) throw new Error(`The engine stopped while starting (exit code ${early}).`);
    try {
      const res = await fetch(`${url}/api/health`);
      if (res.ok) {
        child.once("exit", (code) => !quitting && engineCrashed(code));
        return url;
      }
    } catch {
      /* not listening yet */
    }
  }
  child.kill();
  throw new Error("The engine took too long to start.");
}

function engineCrashed(code) {
  const choice = dialog.showMessageBoxSync({
    type: "error",
    title: "Courtside",
    message: "Courtside's engine stopped unexpectedly.",
    detail: `Exit code ${code}. Details are in ${engine?.logFile}.`,
    buttons: ["Restart Courtside", "Quit"],
    defaultId: 0,
  });
  if (choice === 0) {
    // A downloaded Mac update swaps the app as Courtside quits, so the swap script reopens it instead.
    if (macStaged) relaunchAfterUpdate = true;
    else app.relaunch();
  }
  app.quit();
}

function serveApp() {
  protocol.handle(SCHEME, (request) => {
    const url = new URL(request.url);
    let file = path.normalize(path.join(WEB_ROOT, decodeURIComponent(url.pathname)));
    // Never serve outside the bundle; fall back to index.html for client routes.
    if (!file.startsWith(WEB_ROOT) || !fs.existsSync(file) || fs.statSync(file).isDirectory()) {
      file = path.join(WEB_ROOT, "index.html");
    }
    return net.fetch(pathToFileURL(file).toString());
  });
}

function splashPage({ background, text, muted, track }) {
  return `data:text/html;charset=utf-8,${encodeURIComponent(`<!doctype html><html><head><meta charset="utf-8">
<style>html,body{height:100%;margin:0;background:${background};color:${muted};font:13px "Segoe UI",-apple-system,sans-serif}
body{display:grid;place-items:center;-webkit-app-region:drag;user-select:none}div{display:grid;gap:10px;justify-items:center}
b{color:${text};font-weight:600;font-size:15px}i{width:160px;height:2px;background:${track};overflow:hidden;position:relative}
i::after{content:"";position:absolute;inset:0;width:40%;background:#3b82f6;animation:s 1.1s ease-in-out infinite}
@keyframes s{from{transform:translateX(-100%)}to{transform:translateX(250%)}}</style></head>
<body><div><b>Courtside</b><span>Starting the projection engine…</span><i></i></div></body></html>`)}`;
}

// Back/forward through the app's own pages (the React router pushes real history entries).
function stepHistory(win, delta) {
  if (!win || win.isDestroyed()) return;
  const history = win.webContents.navigationHistory ?? win.webContents; // navigationHistory: Electron 32+
  if (delta < 0 && history.canGoBack()) history.goBack();
  else if (delta > 0 && history.canGoForward()) history.goForward();
}

// The window buttons' colors: over the top bar, or over the plain background of the splash.
function titleBarOverlay(splash = false) {
  const colors = THEMES[theme];
  // One pixel short of the bar, so its bottom border runs under the buttons too.
  return { color: splash ? colors.background : colors.bar, symbolColor: colors.text, height: TOPBAR_HEIGHT - 1 };
}

function createWindow(server, local, splash = false) {
  const win = new BrowserWindow({
    width: 1360,
    height: 900,
    minWidth: 960,
    minHeight: 640,
    title: "Courtside",
    backgroundColor: THEMES[theme].background,
    // No system title bar (white on Windows, whatever the theme). A Mac keeps its traffic lights, inset at the
    // left of the top bar; Windows and Linux draw their window buttons over its right end.
    titleBarStyle: process.platform === "darwin" ? "hiddenInset" : "hidden",
    ...(process.platform === "darwin" ? {} : { titleBarOverlay: titleBarOverlay(splash) }),
    show: false,
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      additionalArguments: [
        `--courtside-server=${server}`,
        `--courtside-version=${app.getVersion()}`,
        `--courtside-local=${local ? "1" : "0"}`,
        `--courtside-store=${STORE ? "1" : "0"}`,
      ],
    },
  });
  win.once("ready-to-show", () => win.show());

  // Mouse back/forward buttons (Windows, Linux) and trackpad swipes (macOS).
  win.on("app-command", (_e, cmd) => {
    if (cmd === "browser-backward") stepHistory(win, -1);
    else if (cmd === "browser-forward") stepHistory(win, 1);
  });
  win.on("swipe", (_e, direction) => {
    if (direction === "right") stepHistory(win, -1);
    else if (direction === "left") stepHistory(win, 1);
  });

  // Links to ESPN, docs, etc. open in the system browser, never inside the app, and mailto: links in the email app.
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (/^(https?|mailto):/.test(url)) shell.openExternal(url);
    return { action: "deny" };
  });
  win.webContents.on("will-navigate", (event, url) => {
    if (!url.startsWith(`${SCHEME}://${HOST}`)) {
      event.preventDefault();
      if (/^https?:/.test(url)) shell.openExternal(url);
    }
  });
  return win;
}

function loadApp(win) {
  if (process.argv.includes("--dev")) win.loadURL(process.env.COURTSIDE_DEV_URL || "http://localhost:5173");
  else win.loadURL(`${SCHEME}://${HOST}/`);
}

function publishUpdate(next) {
  update = { checkedAt: update.checkedAt, canInstall: canInstallUpdates, ...next, current: app.getVersion(), installing };
  for (const win of BrowserWindow.getAllWindows()) {
    if (!win.isDestroyed()) win.webContents.send("courtside:update", update);
  }
}

// Writes each line at once, so the last lines before Courtside quits (installing an update) are kept.
function fileLogger(file) {
  const write = (level) => (...parts) => {
    try {
      fs.appendFileSync(file, `${new Date().toISOString()} ${level} ${parts.join(" ")}\n`);
    } catch {
      /* logging must never break updating */
    }
  };
  return { info: write("INFO"), warn: write("WARN"), error: write("ERROR"), debug: () => undefined };
}

function promptRestart() {
  dialog.showMessageBox({
    type: "info",
    title: "Courtside",
    message: `Courtside ${update.version} is ready to install.`,
    detail: "Restart now, or it installs the next time you close Courtside. Your leagues stay as they are.",
    buttons: ["Restart now", "Later"],
    defaultId: 0,
  }).then(({ response }) => response === 0 && updater?.install());
}

// Downloads a Mac update in the background (mac-update.js). A release that fails 3 times gets the
// download page instead, so a broken download isn't fetched again every 15 minutes.
let macFailures = { version: null, count: 0 };
const macGaveUp = (version) => macFailures.version === version && macFailures.count >= 3;

async function downloadMacUpdate(info, fromMenu, log) {
  macStaged = null; // staging a newer release deletes an older download
  try {
    macStaged = await macUpdate.stage({ info, dir: macUpdateDir(), fetch: net.fetch, log,
      onProgress: (percent) => publishUpdate({ status: "downloading", version: info.version, percent }) });
    publishUpdate({ status: "ready", version: info.version });
    updater?.downloaded();
  } catch (err) {
    updater?.failed();
    log.error(`Couldn't download ${info.version}: ${err?.stack ?? err}`);
    const message = err?.message ?? String(err);
    macFailures = { version: info.version, count: macFailures.version === info.version ? macFailures.count + 1 : 1 };
    publishUpdate(macGaveUp(info.version)
      ? { status: "available", version: info.version, canInstall: false, error: message }
      : { status: "error", version: info.version, error: message, checkedAt: new Date().toISOString() });
    if (fromMenu) {
      const next = macGaveUp(info.version) ? "Download it from" : "Courtside tries again in a few minutes. The latest version is always at";
      dialog.showMessageBox({ type: "warning", title: "Courtside", message: `Couldn't download Courtside ${info.version}.`,
        detail: `${message}\n\n${next} ${RELEASES_URL}` });
    }
  }
}

// On a Mac, after an update: deletes the download, or if macOS wouldn't let Courtside replace its own
// app, shows the downloaded copy to drag into Applications (it isn't flagged, so no Terminal needed).
async function reportMacInstall(log) {
  const dir = macUpdateDir();
  const last = macUpdate.lastInstall(dir);
  if (last) log.info(last.installed ? `Installed ${last.version}` : `Couldn't install ${last.version}: ${last.error}`);
  if (!last || last.installed || last.version === app.getVersion() || !last.app || !fs.existsSync(last.app)) {
    await macUpdate.clear(dir).catch((err) => log.warn(`Couldn't delete ${dir}: ${err.message}`));
    return;
  }
  const folder = path.dirname(macUpdate.bundlePath(process.execPath) ?? "/Applications/Courtside.app");
  const { response } = await dialog.showMessageBox({
    type: "warning",
    title: "Courtside",
    message: `Courtside couldn't finish updating to ${last.version}.`,
    detail: `macOS didn't let it replace the copy in ${folder}${last.error ? ` (${last.error})` : ""}. `
      + "The new version is already downloaded, so you can finish by hand, without Terminal:\n\n"
      + "1. Click Show in Finder.\n2. Quit Courtside (Cmd+Q).\n3. Drag the new Courtside into Applications and click Replace.\n\n"
      + "If macOS asked whether Courtside may modify apps, turn Courtside on in System Settings > Privacy & Security > "
      + "App Management, and the next update installs by itself.",
    buttons: ["Show in Finder", "Later"],
    defaultId: 0,
  });
  if (response === 0) shell.showItemInFolder(last.app);
}

// Starts the swap of a downloaded Mac update as Courtside quits.
function installMacUpdate() {
  try {
    macUpdate.install({ app: macStaged, bundle: macUpdate.bundlePath(process.execPath), dir: macUpdateDir(),
      relaunch: relaunchAfterUpdate });
  } catch (err) {
    console.error("Couldn't start the update:", err);
  }
}

// "0.3.10" > "0.3.9": compares versions number by number.
function isNewer(a, b) {
  const pa = a.split(".").map(Number);
  const pb = b.split(".").map(Number);
  for (let i = 0; i < Math.max(pa.length, pb.length); i++) {
    if ((pa[i] || 0) !== (pb[i] || 0)) return (pa[i] || 0) > (pb[i] || 0);
  }
  return false;
}

// The newest release's version, or null when GitHub can't be reached in a few seconds.
async function latestVersion() {
  const res = await net.fetch(FEED_URL, { cache: "no-store", signal: AbortSignal.timeout(8000) });
  if (!res.ok) return null;
  return /^version:\s*['"]?([\d.]+)/m.exec(await res.text())?.[1] ?? null;
}

// Checks the GitHub releases (app-update.yml, written at build time from package.json's "publish")
// shortly after launch, every 15 minutes, and when the computer wakes up or Courtside comes back to the
// front after a while (timers stop while a laptop sleeps). Updates download in the background and
// install on restart: Windows through electron-updater, a Mac through mac-update.js (see MAC_SELF_UPDATE).
function setupUpdates() {
  if (!app.isPackaged || STORE) return; // development runs have no release feed; the Store has its own
  let autoUpdater;
  try {
    ({ autoUpdater } = require("electron-updater"));
  } catch (err) {
    console.error("Auto-update unavailable:", err);
    return;
  }
  const logs = path.join(app.getPath("userData"), "logs");
  fs.mkdirSync(logs, { recursive: true });
  const log = fileLogger(path.join(logs, "updates.log"));
  autoUpdater.logger = log;
  autoUpdater.autoDownload = UPDATER_INSTALLS;
  autoUpdater.autoInstallOnAppQuit = UPDATER_INSTALLS;
  autoUpdater.disableWebInstaller = true; // releases ship the full installer
  if (MAC_SELF_UPDATE) {
    const problem = macUpdate.installProblem(macUpdate.bundlePath(process.execPath));
    if (problem) log.warn(`Updates open the download page: ${problem}`);
    canInstallUpdates = !problem;
    reportMacInstall(log).catch((err) => log.error(`Couldn't check the last update: ${err?.stack ?? err}`));
  }

  let manual = false; // a check from the Help menu answers "up to date" and errors in a dialog
  // Checks go on while a downloaded update waits to be installed, so a newer release replaces it; those
  // checks leave the waiting update on screen unless they find a newer one.
  const waiting = () => update.status === "ready";
  const giveUpInstall = () => {
    installing = false;
    installWhenReady = false;
  };
  autoUpdater.on("checking-for-update", () => waiting() || publishUpdate({ status: "checking" }));
  autoUpdater.on("update-not-available", () => {
    giveUpInstall();
    publishUpdate({ status: "current", checkedAt: new Date().toISOString() });
    if (manual) {
      dialog.showMessageBox({ type: "info", title: "Courtside", message: "You're up to date.",
        detail: `Courtside ${app.getVersion()} is the latest version.` });
    }
    manual = false;
  });
  autoUpdater.on("update-available", (info) => {
    const fromMenu = manual;
    manual = false;
    if (waiting() && info.version === update.version) {
      // Nothing newer than the waiting update after all (GitHub's release list can lag its files a moment).
      if (installWhenReady) installNow();
      return;
    }
    if (waiting()) log.info(`Courtside ${info.version} replaces ${update.version}, which was waiting to install`);
    const selfInstall = canInstallUpdates && !(MAC_SELF_UPDATE && macGaveUp(info.version));
    if (!selfInstall) giveUpInstall();
    publishUpdate({ status: selfInstall ? "downloading" : "available", version: info.version, percent: 0,
      canInstall: selfInstall, checkedAt: new Date().toISOString() });
    if (MAC_SELF_UPDATE && selfInstall) downloadMacUpdate(info, fromMenu, log);
  });
  autoUpdater.on("download-progress", (p) =>
    publishUpdate({ status: "downloading", version: update.version, percent: Math.round(p.percent) }));
  autoUpdater.on("update-downloaded", (info) => {
    publishUpdate({ status: "ready", version: info.version });
    if (installWhenReady) installNow();
  });
  autoUpdater.on("error", (err) => {
    const message = err?.message ?? String(err);
    if (waiting() && !manual) {
      // A check failed while an update waits: it still installs, now if Update now is waiting on this check.
      if (installWhenReady) installNow();
      return;
    }
    giveUpInstall();
    publishUpdate({ status: "error", version: update.version, error: message, checkedAt: new Date().toISOString() });
    if (manual) {
      dialog.showMessageBox({ type: "warning", title: "Courtside", message: "Couldn't check for updates.",
        detail: `${message.split("\n")[0]}\n\nThe latest version is always at ${RELEASES_URL}` });
    }
    manual = false;
  });

  let lastCheck = Date.now(); // wall-clock time of the last check (the launch check below counts)
  const check = (fromMenu = false) => {
    if (installing || update.status === "downloading" || update.status === "checking") return;
    if (waiting() && fromMenu) return promptRestart();
    manual = fromMenu;
    lastCheck = Date.now();
    autoUpdater.checkForUpdates().catch(() => undefined); // failures also arrive as "error" events
  };
  // Timers stop while the computer sleeps, so the interval alone can go days without firing on a laptop.
  const checkIfDue = () => Date.now() - lastCheck >= UPDATE_CHECK_INTERVAL_MS && check();

  // Quits Courtside and installs the downloaded update.
  async function installNow() {
    installWhenReady = false;
    // The installer replaces the engine's files, so the engine has to be gone first.
    quitting = true;
    await stopEngine();
    if (MAC_SELF_UPDATE) {
      relaunchAfterUpdate = true;
      app.quit(); // will-quit starts the swap
    } else {
      autoUpdater.quitAndInstall(true, true); // install silently, then reopen Courtside
    }
  }
  updater = {
    check,
    // Update now (the popup, the version label or the restart dialog). Runs once, however often it's clicked.
    install: async () => {
      if (update.status !== "ready" || installing) return;
      installing = true;
      // A newer release may be out since this one downloaded: get that one first and install it as soon
      // as it's down, so nobody has to update twice. Offline, the downloaded one installs.
      const latest = await latestVersion().catch(() => null);
      if (latest && isNewer(latest, update.version)) {
        log.info(`Courtside ${latest} is out: downloading it before installing, instead of ${update.version}`);
        installWhenReady = true;
        lastCheck = Date.now();
        autoUpdater.checkForUpdates().catch(() => undefined);
        return;
      }
      await installNow();
    },
    // A Mac download finished (downloadMacUpdate): installs it if Update now is waiting on it.
    downloaded: () => installWhenReady && installNow(),
    // A Mac download failed: Update now can be clicked again once a download is ready.
    failed: giveUpInstall,
  };
  setTimeout(check, 15_000);
  setInterval(check, UPDATE_CHECK_INTERVAL_MS);
  powerMonitor.on("resume", () => setTimeout(checkIfDue, 30_000)); // give the network a moment after waking
  app.on("browser-window-focus", checkIfDue);
}

// "Check for updates" from the Help menu or the version label: answers in a dialog either way.
function checkForUpdatesNow() {
  if (STORE) return shell.openExternal(STORE_UPDATES_URL);
  if (updater) return updater.check(true);
  return dialog.showMessageBox({ type: "info", title: "Courtside",
    message: "Updates are checked in installed copies of Courtside.", detail: `Downloads: ${RELEASES_URL}` });
}

// The page switched themes (or loaded): recolor its window's buttons and the background behind the page.
function applyTheme(win, next) {
  theme = next === "light" ? "light" : "dark";
  try {
    fs.writeFileSync(themeFile(), theme);
  } catch {
    /* the next window just opens dark */
  }
  win.setBackgroundColor(THEMES[theme].background);
  if (process.platform !== "darwin") win.setTitleBarOverlay(titleBarOverlay());
}

// The release notes the What's new dialog shows: desktop/release-notes.md, bundled with the app.
function releaseNotes() {
  try {
    return fs.readFileSync(path.join(__dirname, "release-notes.md"), "utf8");
  } catch {
    return "";
  }
}

// Opens the app menu under the menu button (Windows and Linux, where there's no menu bar).
function popupMenu(win, x, y) {
  const zoom = win.webContents.getZoomFactor(); // the page measures in CSS pixels
  Menu.getApplicationMenu()?.popup({ window: win, x: Math.round(x * zoom), y: Math.round(y * zoom) });
}

const showWhatsNew = (win) => (win ?? BrowserWindow.getAllWindows()[0])?.webContents.send("courtside:whats-new");

function setupIpc() {
  // Only Courtside's own pages may drive updates, recolor the window or open the menu.
  const fromApp = (event) => {
    const url = event.senderFrame?.url ?? "";
    return url.startsWith(`${SCHEME}://${HOST}/`)
      || (process.argv.includes("--dev") && url.startsWith(process.env.COURTSIDE_DEV_URL || "http://localhost:5173"));
  };
  ipcMain.handle("courtside:update-state", () => update);
  ipcMain.handle("courtside:update-install", (event) => (fromApp(event) ? updater?.install() : undefined));
  ipcMain.handle("courtside:update-download", (event) => (fromApp(event) ? shell.openExternal(RELEASES_URL) : undefined));
  ipcMain.handle("courtside:update-check", (event) => (fromApp(event) ? checkForUpdatesNow() : undefined));
  ipcMain.handle("courtside:release-notes", (event) => (fromApp(event) ? releaseNotes() : ""));
  ipcMain.handle("courtside:theme", (event, next) => {
    const win = BrowserWindow.fromWebContents(event.sender);
    if (fromApp(event) && win) applyTheme(win, next);
  });
  ipcMain.handle("courtside:menu", (event, x, y) => {
    const win = BrowserWindow.fromWebContents(event.sender);
    if (fromApp(event) && win && Number.isFinite(x) && Number.isFinite(y)) popupMenu(win, x, y);
  });
}

function buildMenu() {
  const isMac = process.platform === "darwin";
  const template = [
    ...(isMac ? [{ role: "appMenu" }] : []),
    { role: "fileMenu" },
    { role: "editMenu" },
    {
      label: "View",
      submenu: [
        { label: "Back", accelerator: isMac ? "Cmd+[" : "Alt+Left", click: (_item, win) => stepHistory(win, -1) },
        { label: "Forward", accelerator: isMac ? "Cmd+]" : "Alt+Right", click: (_item, win) => stepHistory(win, 1) },
        { type: "separator" },
        { role: "reload" }, { role: "toggleDevTools" }, { type: "separator" }, { role: "resetZoom" },
        { role: "zoomIn" }, { role: "zoomOut" }, { type: "separator" }, { role: "togglefullscreen" }],
    },
    { role: "windowMenu" },
    {
      role: "help",
      submenu: [
        { label: "What's new in Courtside", click: (_item, win) => showWhatsNew(win) },
        { label: "Check for updates…", click: checkForUpdatesNow },
        ...(STORE ? [] : [{ label: "Download page", click: () => shell.openExternal(RELEASES_URL) }]),
        { type: "separator" },
        { label: "Privacy policy", click: () => shell.openExternal(PRIVACY_URL) },
        { label: "Open engine log", click: () => engine && shell.showItemInFolder(engine.logFile) },
        { role: "about" },
      ],
    },
  ];
  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
}

async function boot() {
  theme = savedTheme();
  serveApp();
  setupIpc();
  buildMenu();
  setupUpdates();
  const exe = engineExecutable();
  if (!exe) {
    loadApp(createWindow(process.env.COURTSIDE_SERVER || "http://localhost:8000", false));
    return;
  }
  // The app window needs the engine's address at creation, so a splash covers the start-up.
  const splash = createWindow("", true, true);
  splash.loadURL(splashPage(THEMES[theme]));
  try {
    const url = await startEngine(exe);
    const win = createWindow(url, true);
    win.once("ready-to-show", () => {
      if (splash.isDestroyed()) return;
      win.setBounds(splash.getBounds());
      splash.destroy();
    });
    loadApp(win);
  } catch (err) {
    dialog.showErrorBox("Courtside could not start", `${err.message}\n\nDetails are in ${engine?.logFile ?? "the engine log"}.`);
    app.quit();
  }
}

/** Copies the leagues of a downloaded copy into the Store version's folder. False when Courtside should close instead. */
async function bringLeagues(from, to) {
  const ask = async (message, detail, ...buttons) => buttons[(await dialog.showMessageBox({
    type: "warning", title: "Courtside", message, detail, buttons, cancelId: buttons.length - 1, noLink: true,
  })).response];
  await clearImport(to).catch((err) => console.error("Couldn't clear up an earlier copy:", err));
  while (canImport(from, to)) {
    try {
      // It may be on its way out: someone just closed it.
      for (let tries = 0; isOpen(from) && tries < 10; tries++) await new Promise((done) => setTimeout(done, 300));
      if (!isOpen(from) && await importData(from, to)) return true;
      if (await ask("Close the other Courtside first", "The copy of Courtside you downloaded is still open. "
        + "Close it, then try again, so your leagues come across.", "Try again", "Quit") === "Quit") return false;
    } catch (err) {
      const answer = await ask("Courtside couldn't bring your leagues across", `${err.message}\n\n`
        + "They're still safe in the copy you downloaded. If you start without them, you can add them again here.",
      "Try again", "Start without them", "Quit");
      if (answer !== "Try again") return answer !== "Quit";
    }
  }
  return true;
}

// The Store version keeps to its own data folder (see store-data.js), and brings the leagues of a downloaded copy.
const ownData = STORE && storeDataDir(process.execPath, process.env.LOCALAPPDATA);
const downloadedData = app.getPath("userData");
if (ownData) {
  fs.mkdirSync(ownData, { recursive: true });
  app.setPath("userData", ownData);
}

// One copy at a time: two engines would share one database.
if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on("second-instance", () => {
    const win = BrowserWindow.getAllWindows()[0];
    if (win) {
      if (win.isMinimized()) win.restore();
      win.focus();
    }
  });
  app.whenReady().then(async () => {
    if (ownData && !await bringLeagues(downloadedData, ownData)) return app.quit();
    return boot();
  });
  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0 && engine) loadApp(createWindow(engine.url, true));
  });
}

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") app.quit();
});
app.on("before-quit", (event) => {
  quitting = true;
  if (update.status === "ready" && engineRunning()) {
    // A downloaded update installs as Courtside closes, and it can't replace the engine's files while
    // the engine still runs: stop it, then quit for real.
    event.preventDefault();
    stopEngine().then(() => app.quit());
  }
});
app.on("will-quit", () => {
  if (engineRunning()) engine.child.kill();
  if (update.status === "ready" && macStaged) installMacUpdate();
});
