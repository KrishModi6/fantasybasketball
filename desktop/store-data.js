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

/** Whether a copy of Courtside has the data folder `dir` open: Chromium keeps this file to itself for as long as it runs. */
function isOpen(dir) {
  try {
    fs.closeSync(fs.openSync(path.join(dir, "lockfile"), "r+"));
    return false; // left behind by a crash
  } catch (err) {
    if (err.code === "ENOENT") return false;
    if (err.code === "EBUSY") return true;
    throw err;
  }
}

const partialDir = (to) => path.join(to, "importing");
const remove = (file) => fsp.rm(file, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 });

/** Deletes what a try that didn't finish left in `to`: it can hold the leagues and the key to their sign-ins. */
async function clearImport(to) {
  await remove(partialDir(to));
  if (!fs.existsSync(path.join(to, "courtside.db"))) for (const name of NEEDED) await remove(path.join(to, name));
}

/**
 * Copies a downloaded copy's data into `to`, and leaves `from` as it is. False if that copy was open meanwhile, which
 * could tear the database in two. The database arrives last and everything else is cleared up after a failure, so
 * it can always run again. It never holds up the app: a second click starts another Courtside, and Chromium has that
 * one end the first if it doesn't answer for 20 seconds.
 */
async function importData(from, to) {
  const partial = partialDir(to);
  const has = (dir, name) => fs.existsSync(path.join(dir, name));
  const copy = async (name) => has(from, name) && fsp.cp(path.join(from, name), path.join(partial, name), { recursive: true });
  const place = async (name) => {
    await remove(path.join(to, name));
    if (has(partial, name)) await move(path.join(partial, name), path.join(to, name));
  };
  // The extras aren't worth keeping anyone from their leagues.
  const extras = async (step) => {
    for (const name of EXTRAS) await step(name).catch((err) => console.error(`Left ${name} behind:`, err));
  };
  // Changes whenever something writes to the database.
  const version = () => NEEDED.map((name) => has(from, name) && fs.statSync(path.join(from, name)).mtimeMs).join();
  try {
    await clearImport(to);
    await fsp.mkdir(partial, { recursive: true });
    const before = version();
    for (const name of NEEDED) await copy(name);
    if (isOpen(from) || version() !== before) return false;
    for (const name of NEEDED) if (has(partial, name)) await flush(path.join(partial, name));
    await extras((name) => copy(name).catch((err) => remove(path.join(partial, name)).then(() => { throw err; })));
    await extras(place);
    for (const name of NEEDED) await place(name);
    return true;
  } finally {
    await clearImport(to).catch((err) => console.error("Couldn't clear up after copying:", err));
  }
}

/** Has Windows write a file out now, so a power cut can't leave the leagues' name on a file without them in it. */
async function flush(file) {
  await fsp.chmod(file, 0o600); // a copy of a read-only file is read-only too
  const handle = await fsp.open(file, "r+");
  try {
    await handle.sync();
  } finally {
    await handle.close();
  }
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

module.exports = { storeDataDir, canImport, isOpen, clearImport, importData };
