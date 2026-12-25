# Microsoft Store listing

What to enter on each page of the submission in [Partner Center](https://partner.microsoft.com/dashboard). For the account, the name and the package, see "The Microsoft Store" in [DEVELOPMENT.md](DEVELOPMENT.md).

## Pricing and availability

- **Markets:** all of them, or only the ones you want.
- **Visibility:** public.
- **Price:** free.

## Properties

- **Category:** Sports.
- **Does this app access, collect or transmit personal information?** Yes.
- **Privacy policy URL:** `https://github.com/KrishModi6/fantasybasketball/blob/main/docs/PRIVACY.md`
- **Website:** `https://github.com/KrishModi6/fantasybasketball`
- **Support contact:** an email address, which customers can see, so use one you don't mind being public. It has to be an address and not the GitHub page, because the privacy policy promises one, and not everyone has a GitHub account. Put the same one in `SUPPORT_EMAIL` in `web/src/lib/support.ts` before building the package: it's where the flag button on an AI answer sends reports.
- **System requirements:** an internet connection.

## Age ratings

The questionnaire asks about the app's content. The facts that matter:

- No violence, sexual content, bad language, drugs or horror.
- No gambling: no bets, entry fees, prizes or payouts, and nothing to buy.
- An AI assistant writes answers to what people type.
- People in the same ESPN league can see each other's trade rulings and the note written with them. There's no chat and no location sharing.

## Packages

Upload the `.appx` from the **Microsoft-Store** artifact. Only Windows 10/11 Desktop applies.

## Store listing (English, United States)

**Description**

> See whether a trade or pickup really helps your fantasy basketball team before you make it.
>
> Courtside plays out the rest of your season with the move and without it, then shows what changes: points per week, playoff odds and title odds. When it's a close call, it says so.
>
> TRADES: Both rosters are replayed day by day for the rest of the season. You get a grade, the chance the trade helps and a likely range. Courtside can also search your league for trades that work for both teams.
>
> WAIVERS AND LINEUPS: Every pickup is tested against your real lineup, and you see who to start each day.
>
> MATCHUPS: This week, played out 10,000 times: your chance to win, the likely scores and the players who swing it.
>
> RANKINGS: Every team over the next three weeks and the rest of the season, with projected records.
>
> AI ASSISTANT: Ask about your league in plain English. Answers are written live by generative AI (OpenAI) and can be wrong. Your question and the league details needed to answer it are sent to OpenAI. You can report any answer with the flag button next to it.
>
> Try the demo league first: it needs no account and no fantasy team. To use your own league, you need an ESPN fantasy basketball league or a league file to import. Courtside supports head-to-head points and category leagues, not roto.
>
> Courtside is free and open source, with no ads. It runs on your computer and never changes anything in your ESPN league. Uninstalling it also deletes the data it saved.
>
> Courtside is an independent project. It isn't affiliated with or endorsed by ESPN, the NBA or OpenAI.

**Short description**

> Fantasy basketball trades, pickups and matchups, checked by playing out the rest of your season.

**What's new in this version:** leave it blank the first time. After that, use the new section of `desktop/release-notes.md`.

**Screenshots:** the pictures in [images/store](images/store), in order.

**Store logo, 1:1 app tile icon:** [images/store/icon-300.png](images/store/icon-300.png)

**Search terms:** `fantasy basketball`, `trade analyzer`, `waiver wire`, `lineup`, `projections`, `matchup`, `rankings`

## Submission options

**Why does the app need runFullTrust?**

> Courtside is a Win32 desktop app built with Electron and packaged as MSIX. It needs full trust to run as a normal desktop program and to start its own bundled calculation engine (courtside-engine.exe), which only the app itself talks to, on 127.0.0.1. It never asks for administrator rights and installs no drivers or services.

**Notes for certification**

> No account or sign-in is needed to test. Open the app, choose "Demo league" and press "Create demo league". Then open Team and choose any team, because the lineup, waiver and assistant advice is written for one team. Everything can be tried there except league votes and rulings on completed trades, which need a real ESPN league.
>
> Trades: open Trades, choose two teams, tick a player on each and press "Evaluate trade".
>
> The app uses live generative AI in one place, the Assistant page, and only when the user asks something. Answers are labelled as AI. To try it, open Assistant and ask "Who should I pick up this week?". The flag button next to an answer opens an email to the developer that reports it.
>
> Connecting a real league is optional and needs the user's own ESPN fantasy league. The app only reads from ESPN.
>
> The first start can take up to a minute while the bundled engine starts. An internet connection is needed for NBA statistics and the assistant.
>
> There is no gambling, no payment and no prize in the app.
