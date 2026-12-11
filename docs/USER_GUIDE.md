# User guide

## Getting in

- **Invited by your commissioner?** In the desktop app, choose **Join with invite** and paste the message or code they sent (it starts with `CS1.`). Courtside connects the league for you, with no league ID or ESPN cookies to find. On a shared server, open the invite link instead, create an account and pick your team.
- **Setting up a league yourself?** The desktop app needs no account (on a shared server, create one first). Then choose one of:
  - **Demo league:** a practice league with 8, 10 or 12 sample teams. Start here if you only want to look around.
  - **Connect ESPN:** for an ESPN league. See [Connecting an ESPN league](#connecting-an-espn-league).
  - **Import file:** for Yahoo, Sleeper or anything else. See [Importing from a file](#importing-from-a-file).

Then press **Invite** in the top bar. In the desktop app that makes an invite code: copy the invite message (download link, steps and code) and send it to your league. For a private ESPN league the code includes your ESPN cookies, so send it only to people in your league. On a shared server it makes an invite link instead.

Pick your team on **Desk** or **My team**. Courtside remembers your choice across pages. If you connected an ESPN league with your own cookies, Courtside recognizes your team from your ESPN login on its next refresh, so there's nothing to pick. You can change it later under **League > Members**.

Courtside reopens where you left off. Use **Alt+Left** to go back or choose **All leagues** in the league menu to switch leagues.

Press **Ctrl+K** (**Cmd+K** on Mac) to search for a player, team or tool. **More** opens the full list of sections. On small screens, use the menu beside the Courtside logo. Sound effects start muted. Use the speaker in the top bar to turn them on.

## Connecting an ESPN league

1. On a computer, open your league on [ESPN Fantasy Basketball](https://fantasy.espn.com/basketball/).
2. Copy the whole address from the top of the browser. It should contain `leagueId=` followed by a number. The number alone also works.
3. In Courtside, choose **Connect ESPN**, paste it, pick the season and leave `espn_s2` and `SWID` empty.
4. Press **Connect league**. If it works, you're done.
5. If ESPN refuses access, the league is private. Get your two cookies (below), paste them in and press **Connect league** again.

If ESPN returns "404", check the league address and the season.

### Finding your ESPN cookies

Cookies are small values your browser saves to keep you signed in. Courtside needs two of them, `espn_s2` and `SWID`, to read a private league.

1. On a computer, sign in at fantasy.espn.com and open your league.
2. Open developer tools: **F12**, or Cmd+Option+I on a Mac (in Safari, first turn on developer features in Settings > Advanced).
3. In Chrome or Edge, open the **Application** tab (it may be hidden behind **»**). In Firefox or Safari, open **Storage**.
4. Open **Cookies** and select the espn.com entry.
5. Find `espn_s2`, double-click its value, copy it and paste it into Courtside.
6. Do the same for `SWID`, keeping the curly brackets.

**Keep these private.** Anyone who has them could act as you on ESPN, so keep them out of chats, screenshots, slides and screen recordings. Courtside stores them encrypted and uses them to read your league. An invite code for a private league includes them.

If your league later stops refreshing because the cookies expired, the owner can paste new ones under **League > Data and sync**.

## Importing from a file

1. In **Import file**, download the example CSV and open it in Excel or Google Sheets.
2. Put one player on each row, with the team name under `team` and the player's full name under `player`. `owner` and `slot` are optional.
3. Save or download it as CSV, choose the file and press **Import league**.

Check the league feed for names Courtside couldn't match. Imported rosters don't update on their own: after a trade or pickup, import a new file, which adds a new league. File formats are in [CONNECTORS.md](CONNECTORS.md#file-import).

## Pages

**Desk.** See your record, power rank, playoff chances and current opponent alongside your roster.

- **Best five** fills the five court positions with eligible players from your roster. It skips IR, projected absences and anyone without a game in the next seven days. In points leagues, switch from **Projected** to **Last 10** to compare recent form. Click a jersey to inspect that player.
- **Roster** lets you test an absence. Uncheck a player to see who takes the spot, then use **Test week** under the court to compare simulated win odds with and without the players you unchecked. The quick estimate on the Desk stays unchanged. These tests leave your real roster untouched.
- **Daily lineup** uses your league's actual starting slots for each day. Use it to decide who to start.
- **Season outlook** opens the selected week's matchup. **Waiver options** shows possible pickups and the projected change in points per week.
- **League activity** shows trades, joins and sync updates. NBA news appears when available.
- **NBA games:** today's games (and tomorrow's, behind a button) with the team Courtside's game model picks, its chance to win, the predicted score, the main reason, and who is out. Once a game starts it shows the score, and a finished game says whether the pick was right. The odds are the ones from before tip-off. They come from a file Courtside publishes a few times a day, so the panel needs the internet and is hidden when it can't be read or there are no games.

**Rankings.** Every team ranked by *power score*. This season's record counts for the share of the regular season already played; for the rest, it's the projected *all-play win rate*: how often the team would beat every other team, every remaining week. In week 1 it's all projection, halfway it's half each. Hover a power score to see the mix. **Luck** (points leagues) is how many points a week the team's players have been scoring above or below what their chances were worth, counted as often as its best lineups will start them; a team well above zero is likelier to cool off. Select a team's row to see **why**:
- fantasy points per week from each stat vs league average;
- who produces them;
- empty lineup slots, games stuck on the bench and schedule volume;
- injuries.

**My team.** Use the team switcher or select a team in the Desk's power rankings to inspect another roster.

- **Roster:** projected FP/G, recent form, **xFP/G** and **Luck** (as on **Players**), games in the next 7 days, expected starts and points per week, value over replacement. On game days, **Today** shows each player's fantasy points so far. **Last 10** needs at least 3 games, counting the end of last season while this one is young, so it stays blank for players who sat out last season's final stretch until they've played 3 games this season.
- **Daily lineup:** the optimal lineup for each of the next 7 days. *Confidence* is the chance a starter outscores the best bench player who could take that slot. "Locked in" means nobody could replace him.
- **Improve my team:**
  - weak spots, ranked by points at stake;
  - add/drop moves simulated against your real lineup (never dropping the player in your IR slot, since a healthy pickup can't take his spot);
  - this week's streaming adds (with your league's acquisition limit). A player marked **waivers** counts only the games after his claim clears, and the player you drop for him plays until then.
- **Schedule:** projected score ± 1 standard deviation for upcoming weeks, including the two-week playoff rounds.

**Players.** Free agents, rostered players, or everyone. Filter by position, search, and sort by projection, rest-of-season value, games next week and more. Click a player to see exactly how the projection was built:
1. the three sources and their weights;
2. how much this season's games count so far (from 15 games on, only this season counts);
3. every adjustment applied (injuries, team change, league overrides), with its cap;
4. what moved the ML model;
5. the projection per game next to his actual averages this season.

**Watchlist.** Use the bookmark in a player's profile to save him. Add a scouting note, check recent news and availability, or open the trade and pickup tools. Bookmarks and notes are saved for your account and league in this browser or desktop app. They stay on this device. Clearing app or browser storage removes them.

**Breakouts.** The players most likely to have a breakout season: fantasy points per game up by 5 or more over last season, to at least 20. Each has a chance set before the season, the kinds of evidence behind it (minutes, usage, efficiency, age and experience, ESPN's projection), the FP/G that would make it a breakout for him (his line), and how this season is going. A player past his line over 8 or more games is marked **on pace**. Filter to free agents to find candidates you can still add.

**Matchups.** Pick a week and see every scheduled matchup with a quick win estimate, or pair any two teams. The selected matchup is simulated 10,000 times, game by game, and shows:
- each team's chance to win, with its projected score and the range it lands in 80% of the time;
- the distribution of scores and of the winning margin;
- day-by-day expected points and how many games each team has left;
- every player's expected points, range and **swing** (how much a big week from him raises the team's chance to win).

Uncheck a player to see the odds if he sits, e.g. to decide on a questionable starter or whether to stream. Use *Reset lineups* to undo. During a live week, points already scored are included.

**Win chance by day** shows how a matchup's odds moved through the week: a chart, then a row for each day with each team's chance going into that day's games, the change since the day before, the score at that point and when it was saved. It ends with **Now** (the simulation above) during the week, or with **Final** (who won) once the week is over. Pick a past week and select any row of its results to see that matchup. Courtside can't work out afterwards what its odds were on an earlier day, so it saves every matchup's odds each time it refreshes your league, starting with 0.6.10. Days it didn't refresh (Courtside closed all day) say **Not refreshed**, and weeks before 0.6.10 have none.

**Trades**
- **Analyze a trade:** pick both teams and tick players. For a three-team trade, switch to **3 teams**, tick what each team gives and pick which team gets each player in the **To** column. The result shows each side's gain per week and for the rest of the season, the fantasy-playoff weeks, and playoff and title odds before and after, then a numbered list of the math (for every team in a three-team trade). "Uneven" trades automatically drop the weakest player or pick up a free agent, just like in real life. A trade never gets credit for what you could do on waivers anyway: an open roster spot is filled from free agents before the trade is compared, pickups come from the third-best free agent down (the best go fast), an injured player you get goes in an empty IR slot rather than costing you a drop (but never opens a spot for a pickup, and once he's back your weakest player is dropped, which the math names with the date), and a player who projects below that free agent counts as one when he's traded away or dropped. So two or three bench players don't add up to a star.
- **Find trades:** compares player value above waivers, then simulates comparable packages for each lineup. Deals with stronger benefits for both teams rank higher. By default it looks at **1-for-1 and 2-for-2** trades only. Under **Package** you can pick 1-for-1 only, 2-for-2 only, 3-for-3 only, give 2 get 1, give 1 get 2, or any size up to 2-for-2. If no 2-for-2 or 3-for-3 qualifies, it says how many it checked. Switch to **3 teams** for three-team trades: you send a player to one team, that team sends one on to a third, and the third sends one back to you. That finds deals a two-team trade can't, like when the team with the player you want doesn't want anyone of yours. Leave **Including** on **Any two teams** to search the whole league, pick one team to only see rotations with them (Courtside tries every other team as the third), or pick a second team under **and** to only see rotations between those two.
- **Target a player:** tick up to 3 players on another team and click **Find offers**. Courtside tries every offer of 1, 2 or 3 of your players (pick the most under **Offer**), simulates the best ones for both teams, and lists offers that meet both teams' lineup thresholds, best for you first, grouped by how many players you send. If none qualifies, it may show comparable packages that narrowly missed the other team's lineup threshold. A player's card on another team has a **What to offer** button that opens this with them picked. **Analyze** opens any offer in the analyzer.
- **Shop a player:** for when someone wants one of your players but won't make an offer. Tick up to 3 of your players, pick the team that wants them (or leave **Any team**) and click **Find what to ask for**. Courtside tries every package of their players, simulates the best ones for both teams, and lists comparable returns that meet both teams' lineup thresholds, best for you first. By default it asks for as many players as you give; **Ask for** lets you ask for more (they then pick up a free agent for the open spot, which can make a deal look fairer on paper than a manager would think). Your own player's card has a **What to ask for** button that opens this with them picked and searches every team.
- **League board:** share a trade idea (with a note) so the whole league can see the numbers. They're re-scored after every refresh; ideas that went through on ESPN are marked **Happened**, and ones a roster move ruled out are marked **No longer possible**. Above the ideas, **Recent moves** lists the league's real trades, pickups and drops. **League vote** lists every trade that went through: anyone in the league can vote **Fair** or **Not fair** on each (click your vote again to take it back), and everyone sees the count. Trade ideas and board posts can't be voted on until they actually happen. Votes are opinions, like rulings: they change none of Courtside's numbers and nothing on ESPN. In the desktop app the count is shared between everyone's apps for ESPN leagues, one vote per app, and voting needs a connection. If your league's admin has ruled on a trade, its post is tagged **Admin: Fair** or **Admin: Not fair**, and **League admin's rulings** lists each ruling with the admin's note and Courtside's numbers from when they ruled. A ruling is the admin's own call: it doesn't change Courtside's numbers or verdict, and it can't block or undo anything on ESPN.

**League.** Standings, scoring rules, members and which team each manages. Owners also see invite links, refresh settings, ESPN cookies, and delete. In the desktop app everyone runs their own copy, so league mates who join with your code don't appear as members on your computer; the app shows the number of teams instead.

**Admin.** Only the league's admin sees this tab. It lists trades to rule on, each with Courtside's change per week, playoff and title odds, and verdict for every team, so you can pick **Fair** or **Not fair** and add a note. You can change or withdraw a ruling later.
- **Which trades:** real trades show up once a refresh finds them, and so does anything on your league board. In the desktop app, trades your friends post stay on their own computers, so to rule on one, analyze it under **Trades** and post it to your own board.
- **Finished trades:** the players have already moved, so the numbers come from undoing the trade on today's rosters. The row says so.
- **Who sees rulings:** everyone in the league, under **Trades > League board** and in the league feed. In the desktop app, everyone needs a version with rulings, and it only works for ESPN leagues (a demo or file league's rulings stay on your computer). A ruling made while you're offline goes out when you're back; withdrawing one needs a connection, and says so if it can't reach the league.
- **What a ruling does:** it's only a label. Courtside reads from ESPN and never writes to it, so a real veto still happens on ESPN, and Courtside's numbers and verdict stay as they are.
- **Who the admin is:** whoever connected the league with their own ESPN details. A copy joined with an invite code isn't the admin, unless its owner runs the league and enters their admin code under **League admin** on the League tab. The tab appears right after. If two people connected the same ESPN league by hand, the first one to make a ruling becomes the admin, and the other copy stops showing this tab.

**Glossary.** Not sure what a number means? Point at any label with a dotted underline to see its definition, or choose **More > Glossary** for the full list in plain English.

## Adjusting a projection

If you know something the data doesn't yet (a confirmed starting role, an absence), open the player and choose **Adjust projection for this league**. Overrides are capped at ±15% minutes, apply to the whole league, and are logged in the feed so everyone can see them.

## Desktop & phone

- **Desktop:** install *Courtside Setup.exe* (Windows) or the DMG (macOS). On the sign-in screen, set the server address to your league's Courtside server.
- **Phone:** open the website and use *Add to Home Screen*. It works like an app.

## FAQ

**What does "80% range" mean?** In 80% of the 10,000 simulated matchups, the score lands between the two numbers. One time in 10 it's lower than the first, one time in 10 higher than the second. A wide range means an unpredictable week.


**Why is a player's FP/G different from ESPN's?** ESPN is one of three inputs. The blend weights come from a backtest in which the blend was more accurate than ESPN alone (Methodology page). As the season goes on, this season's games take over stat by stat, and from a player's 15th game they're all that counts.

**Why does a trade that adds value still say "neutral"?** The verdict is based on your *lineup-adjusted* output. Two good players who play the same days or positions may not both start. The threshold is ±1% of your rest-of-season points.

**How often does data update?** Every hour by default (the league owner can change it), and again whenever you open Courtside and the data is more than 30 minutes old. While games are on (the status bar says **Live**), every 3 minutes as long as Courtside is open. Tonight's games count toward projections the next morning, once they're final. Anyone can press **Refresh** in the top bar. Trades and waiver moves made on ESPN show up in the league feed and under **Trades > League board** after the next refresh.
