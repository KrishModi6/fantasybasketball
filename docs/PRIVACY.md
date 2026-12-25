# Privacy policy

Last updated: December 25, 2026

Courtside is a free, open source app for fantasy basketball. It runs on your own computer. There's no Courtside account, and the app has no ads, no analytics and no crash reporting. This page says what it stores, what it sends, and to whom. It covers the Windows and Mac apps, however you got them.

## What stays on your computer

- **Your leagues:** settings, teams, managers' names, rosters and transactions, plus the rulings, votes and notes you add.
- **Your ESPN sign-in**, if you connect a private league: two cookies you paste in (`espn_s2` and `SWID`). Courtside encrypts them, along with an OpenAI key or admin code if you enter one. The key that unlocks them is on the same computer, so anyone who can open your files could read them.
- **Assistant conversations**, the app's settings, logs, and downloaded NBA statistics.

It's all in Courtside's data folder:

| Your copy | Folder |
|---|---|
| Microsoft Store | Inside `%LOCALAPPDATA%\Packages`, in Courtside's `LocalState` folder |
| Windows installer | `%APPDATA%\Courtside` |
| Mac | `~/Library/Application Support/Courtside` |

**Moving from the downloaded Windows version to the Microsoft Store?** The first time the Store version opens, it copies the other one's leagues, ESPN sign-ins and assistant conversations. The originals stay in `%APPDATA%\Courtside` until you delete that folder.

## What Courtside sends, and to whom

Like any website you visit, each of these services sees your IP address when the app contacts it.

- **ESPN:** your league's ID and, for a private league, your two ESPN cookies, so ESPN lets the app read your league. This happens when you connect a league and each time it refreshes. Courtside only reads. It never changes anything on ESPN. The app also asks ESPN for public injuries, news and scores.
- **NBA statistics:** the app downloads public statistics from Courtside's file server (Amazon Web Services), GitHub and, now and then, NBA.com. These requests say nothing about you or your league. Amazon's logs of the file server are kept for 90 days.
- **The AI assistant, only when you ask it something:** your question and the league details needed to answer it, which can include team names, managers' names, rosters, records, and league votes and rulings. They go through Courtside's own service (hosted by Cloudflare) to OpenAI, which writes the answer. Your ESPN cookies are never included. Courtside's service doesn't save questions or answers. To keep one person from using up the shared allowance, it counts the AI requests your questions make, per copy of the app, using a random ID, and per internet connection, using a scrambled code that changes every day instead of your IP address. It deletes both counts within about a day. OpenAI keeps questions and answers for at least 30 days and [says it doesn't train its models on them](https://developers.openai.com/api/docs/guides/your-data). If you use your own OpenAI key, questions go straight to OpenAI under your account's terms.
- **Trade rulings and votes, in ESPN leagues:** so everyone in a league sees the same rulings, they go through the same Courtside service. The app looks for new ones under a code made from your league's ID and season. When a league admin rules on a trade, it sends the ruling, their note, the trade's teams and players, and Courtside's numbers for it. When you vote, it sends your vote and the same details of the trade, under a random ID instead of your name. Other people see the totals, not who voted for what. Someone outside your league who knows its ESPN ID could look these up too, so keep private things out of notes.
- **Flaim:** the downloaded versions have a form for connecting a league through Flaim, which doesn't work at the moment. If you fill it in anyway, your Flaim token goes to Flaim.
- **Updates:** copies from GitHub check GitHub for new versions, using a random ID. The Microsoft Store updates its own copies.
- **Spell check:** the first time you type in the app on Windows, it may download an English dictionary from Google. What you type isn't sent.

Courtside doesn't sell your information or use it for ads.

**Invite codes** go only to the people you give them to. A code for a private league can contain your ESPN cookies, and the app warns you before it makes one. Give it only to people you'd trust with your ESPN account.

## Your choices

- **Skip the assistant.** Nothing goes to OpenAI unless you ask it a question.
- **Delete a conversation** in the Assistant's History, or **a league** on its League tab. That removes it from your computer, and deleting a league deletes its conversations too. It doesn't remove what OpenAI keeps.
- **Withdraw a vote or a ruling** in the app, and it's deleted from Courtside's service too, though a trade people voted on stays listed there. Until then they're kept, so the league can look back at them. To have a league's shared votes and rulings deleted, contact us.
- **Cut off ESPN access** by deleting the league, which deletes your ESPN cookies from Courtside. If you moved to the Store version, delete the league in the older copy too, or delete its folder. If someone else may have your cookies, change your ESPN password too.
- **Uninstall.** Uninstalling the Microsoft Store version deletes its data from your computer. With the other versions, uninstall Courtside, then delete the folder above.

## Children

Courtside isn't aimed at children under 13 and doesn't knowingly collect their information.

## Changes and contact

If this policy changes, the new version goes on this page with a new date, and [its history](https://github.com/KrishModi6/fantasybasketball/commits/main/docs/PRIVACY.md) shows what changed.

Questions, or a deletion request? [Open an issue on GitHub](https://github.com/KrishModi6/fantasybasketball/issues/new/choose). It needs a free GitHub account, and anyone can read it, so leave out private details. If you got Courtside from the Microsoft Store, you can also email the support address on its Store page.

Courtside is an independent project. It isn't affiliated with or endorsed by ESPN, the NBA or OpenAI.
