// Where the Microsoft Store version of Courtside keeps its data, and how it gets the leagues from a copy
// downloaded from GitHub.
//
// Windows gives every Store app a folder of its own and deletes it when the app is uninstalled. It also redirects
// what a Store app writes in %APPDATA%: new files land in a hidden folder, while files that were there already
// change in place. Sharing %APPDATA%\Courtside with a downloaded copy would split one database over two folders,
// so the Store version keeps to its own folder and copies the other one's leagues the first time it opens.

const fs = require("node:fs");
const fsp = require("node:fs/promises");
const path = require("node:path");

// The key that unlocks saved ESPN sign-ins, and the leagues. The database goes last: having it means having it all.
const NEEDED = ["engine-secret", "courtside.db-wal", "courtside.db"];
// Settings, conversations with the assistant, and NBA data that would be downloaded again. The rest is Electron's
// and logs.
const EXTRAS = ["window-theme", "Local Storage", "engine-cache"];

/** The Store version's own data folder, from where Windows installed it, or null for any other copy. */
function storeDataDir(exe, localAppData) {
  // C:\Program Files\WindowsApps\<name>_<version>_<processor>_<language, usually empty>_<publisher's hash>\app\...
  const found = /\\WindowsApps\\([^\\_]+)_[\d.]+_[^\\_]*_[^\\_]*_([a-z0-9]{13})\\/i.exec(exe);
  return found && localAppData ? path.join(localAppData, "Packages", `${found[1]}_${found[2]}`, "LocalState", "Courtside") : null;
}

/** True until the Store version's folder `to` has leagues, if `from`, a downloaded copy's folder, has some to bring. */
const canImport = (from, to) => !fs.existsSync(path.join(to, "courtside.db")) && fs.existsSync(path.join(from, "courtside.db"));

/** Whether a copy of Courtside has the data folder `dir` open: it keeps this file to itself for as long as it runs. */
function isOpen(dir) {
  try {
    fs.closeSync(fs.openSync(path.join(dir, "lockfile"), "r+"));
    return false; // left behind by a crash
  } catch (err) {
    return err.code !== "ENOENT";
  }
}

/**
 * Copies a downloaded copy's data into `to`, and leaves `from` as it is. False if that copy was opened meanwhile,
 * which could tear the database in two. Nothing in `to` counts until the database is there, so it can always run
 * again. It never holds up the app: Windows ends one that doesn't answer a second click for 20 seconds.
 */
async function importData(from, to) {
  const partial = path.join(to, "importing");
  const remove = (dir) => fsp.rm(dir, { recursive: true, force: true });
  const copy = async (name) => fs.existsSync(path.join(from, name))
    && fsp.cp(path.join(from, name), path.join(partial, name), { recursive: true });
  await remove(partial);
  await fsp.mkdir(partial, { recursive: true });
  for (const name of EXTRAS) {
    await copy(name).catch((err) => {
      console.error(`Left ${name} behind:`, err); // not worth keeping anyone from their leagues
      return remove(path.join(partial, name));
    });
  }
  for (const name of NEEDED) await copy(name);
  if (isOpen(from)) return false;
  for (const name of [...EXTRAS, ...NEEDED]) {
    await remove(path.join(to, name)); // from a try that didn't finish
    if (fs.existsSync(path.join(partial, name))) await move(path.join(partial, name), path.join(to, name));
  }
  await remove(partial).catch(() => {});
  return true;
}

/** Windows won't rename a folder while a virus scanner has one of its new files open, which passes in a moment. */
async function move(from, to) {
  for (let tries = 0; ; tries++) {
    try {
      return await fsp.rename(from, to);
    } catch (err) {
      if (tries === 20) throw err;
      await new Promise((done) => setTimeout(done, 250));
    }
  }
}

module.exports = { storeDataDir, canImport, isOpen, importData };
