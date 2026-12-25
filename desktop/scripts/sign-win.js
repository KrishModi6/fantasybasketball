// electron-builder settings for a signed Windows build: package.json's own, plus a signature on every program in
// the app and on the installer. `npm run dist:win:signed` uses them, in the release workflow once it has something
// to sign with; see "Signing the Windows app" in docs/DEVELOPMENT.md.
//
// SIGNTOOL is the path of Windows' signtool.exe, and SIGN_WITH a JSON list of the signtool options that say which
// certificate to use.

const { execFile } = require("node:child_process");
const { promisify } = require("node:util");
const { build } = require("../package.json");

const { SIGNTOOL, SIGN_WITH } = process.env;
if (!SIGNTOOL || !SIGN_WITH) throw new Error("Set SIGNTOOL and SIGN_WITH to build a signed app.");

// The timestamp keeps a signature good after the certificate runs out.
const SIGN = ["sign", "/fd", "SHA256", "/tr", "http://timestamp.acs.microsoft.com", "/td", "SHA256", ...JSON.parse(SIGN_WITH)];

const signtool = (...args) => promisify(execFile)(SIGNTOOL, args);

async function sign({ path: file }) {
  // Python's and Microsoft's own files arrive signed by them: leave those as they are.
  if (await signtool("verify", "/pa", file).then(() => true, () => false)) return;
  // Signing asks two services on the internet, for over a hundred files: one hiccup shouldn't end the build.
  for (let tries = 1; ; tries++) {
    try {
      return await signtool(...SIGN, file);
    } catch (err) {
      if (tries === 3) throw err;
    }
  }
}

module.exports = {
  ...build,
  forceCodeSigning: true,
  win: {
    ...build.win,
    signExts: [".dll", ".pyd"], // besides every .exe
    signtoolOptions: { signingHashAlgorithms: ["sha256"], sign },
  },
};
