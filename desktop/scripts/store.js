// electron-builder settings for the Microsoft Store package: package.json's own, but an .appx in place of the
// installer. `npm run dist:store` packs the Windows app `dist:win` just built into one; see "The Microsoft Store"
// in docs/DEVELOPMENT.md.
//
// The package isn't signed: Microsoft signs it once it's accepted, which is why nobody who installs from the Store
// gets a warning. It has to carry the identity Partner Center gave the app, under Product identity.

const { build } = require("../package.json");

// Not secret: every copy of the app carries these. Until the app has a place in the Store, a made-up identity
// builds a package to test with, which the Store would refuse.
const IDENTITY = {
  identityName: "Courtside.Practice", // Package/Identity/Name
  publisher: "CN=Courtside Store practice", // Package/Identity/Publisher
  publisherDisplayName: "Courtside", // Package/Properties/PublisherDisplayName
};

module.exports = {
  ...build,
  extraMetadata: { description: "Projections, rankings and league tools for fantasy basketball" },
  win: { ...build.win, target: ["appx"] },
  appx: {
    ...IDENTITY,
    applicationId: "Courtside",
    displayName: "Courtside",
    backgroundColor: "transparent", // the icons in build/appx bring their own background
    languages: ["en-US"],
    minVersion: "10.0.19041.0", // Windows 10 2004
    maxVersionTested: "10.0.26100.0",
    artifactName: "${productName}-Store-${version}.${ext}",
  },
};
