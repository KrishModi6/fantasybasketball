// Where the Microsoft Store version of Courtside keeps its data, and how it gets the leagues from a copy
// downloaded from GitHub.
//
// Windows gives every Store app a folder of its own and deletes it when the app is uninstalled. It also redirects
// what a Store app writes in %APPDATA%: new files land in a hidden folder, while files that were there already
// change in place. Sharing %APPDATA%\Courtside with a downloaded copy would split one database over two folders,
// so the Store version keeps to its own folder and copies the other one's leagues the first time it opens.

const fs = require("node:fs");
const path = require("node:path");

// The leagues, the key that unlocks their saved ESPN sign-ins, the settings, and downloaded NBA data (it would be
// downloaded again). The rest is Electron's and logs.
const KEPT = ["courtside.db", "courtside.db-wal", "engine-secret", "window-theme", "Local Storage", "engine-cache"];

/** The Store version's own data folder, from where Windows installed it, or null for any other copy. */
function storeDataDir(exe, localAppData) {
  // C:\Program Files\WindowsApps\<name>_<version>_<processor>_<language, usually empty>_<publisher's hash>\app\...
  const found = /\\WindowsApps\\([^\\_]+)_[\d.]+_[^\\_]*_[^\\_]*_([a-z0-9]{13})\\/i.exec(exe);
  return found && localAppData ? path.join(localAppData, "Packages", `${found[1]}_${found[2]}`, "LocalState", "Courtside") : null;
}

/** True when `to` is new and `from`, a downloaded copy's data folder, has leagues to bring along. */
const canImport = (from, to) => !fs.existsSync(to) && fs.existsSync(path.join(from, "courtside.db"));

/** Copies a downloaded copy's data into the new folder `to`. `from` stays as it is; `to` appears complete or not at all. */
function importData(from, to) {
  const partial = `${to}.partial`;
  fs.rmSync(partial, { recursive: true, force: true });
  fs.mkdirSync(partial, { recursive: true });
  for (const name of KEPT) {
    if (fs.existsSync(path.join(from, name))) fs.cpSync(path.join(from, name), path.join(partial, name), { recursive: true });
  }
  fs.renameSync(partial, to);
}

module.exports = { storeDataDir, canImport, importData };
