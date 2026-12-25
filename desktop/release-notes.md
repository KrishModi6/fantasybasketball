Courtside runs on your computer: projections, power rankings, matchup simulations, trade analysis and the AI assistant. Nothing to host and no account to make.

## What's new in 7.4.2

- **Scores keep up while the app is in the background.** During games Courtside now refreshes your ESPN league every 3 minutes even when it's minimized or behind other windows. Before, the 3-minute refresh stopped whenever you couldn't see the page.
- **Win odds are saved before tip-off.** Courtside refreshes once in the 15 minutes before the day's first game, so each day in **Matchups** starts from odds that know the latest injuries. The app has to be running.
- **A fuller win-chance chart.** It keeps a point about every 10 minutes during games. A day whose first refresh came after its games started now says **After tip-off**, not **Not refreshed**.
- **The built-in AI's daily allowance is getting smaller.** The Assistant works out of the box on a key that every copy of Courtside shares, so a tighter limit keeps one person from using it up for everyone. It covers about 40 to 75 questions a day on each computer. If you reach it, add your own OpenAI key in the Assistant's settings to keep going.

## In 7.4.1

- **The Windows installer no longer vanishes on the first try.** On some computers it closed by itself a second or two after starting, before installing anything. In our tests that hit 12 of 80 first installs of 7.4.0, and none of 160 with the fix. Updates from inside the app weren't affected.
- **Windows can tell what Courtside is.** The engine that runs behind the app had no name, version or publisher in Windows, which can make virus scanners suspicious. Now it has all three, and Microsoft Defender scans every new version before it's released.
- **Points per week hold up at the end of the season.** On the last day of the regular season and in the playoffs, Rankings, Overview and the Team page counted a nearly finished week as a full one, so a 1,300-point team could show 890, and far less by the last day of the final.
- **Category trades: the 80% range fits the stated chance.** The range was too narrow, most of all in the playoffs, and could sit entirely below zero beside a 26% chance that the trade helps. A pickup's gain "a week" now means the same as a trade's.
- **Leagues where every category counts as a win:** the week that just ended no longer drops out of the projected standings until ESPN posts it. In midseason that moved playoff odds by up to 16 points for a few hours, and after the last week it could show the wrong team in the playoffs.
- **Leagues that score offensive and defensive rebounds** now count rebounds in xFP/G and luck.
- **Stat lines add up.** The points by stat in a trade now match the trade's total, and a team's match its players' points.
- **Security updates.** Courtside now runs on current versions of Electron, its updater and the packages that handle logins and web pages. That closes known security holes. The download is about 40 MB bigger on Windows and 20 MB bigger on a Mac. You stay signed in, and your ESPN connection is kept.
- **Smaller fixes:** the final keeps its score and its winner on the Overview after the season, even when a tiebreak decided it. A teammate's finished game no longer counts as one he'll miss. A suspension ends on its date. On a phone, the Players list shows its numbers without scrolling sideways. In a small or zoomed-in window, the theme button stays clear of Windows' own buttons. Imported files can be up to 8 MB, and a player listed on two teams stays on the first one, with a note in the league's activity.

## In 7.4.0

- **Projections account for who is out.** When a teammate sits, his minutes now go mostly to players at his position, and more to small roles than to big ones. Over 57,705 real games, players with 20 to 30% of their team missing had scored 8% more than the old projection said. Now the gap is under 1%.
- **Injured players come back gradually.** ESPN's return date is the first day a player might be back, and Courtside used to count him as back that day. In real injury reports since January 2024, players listed Out played the first game after that date 21% of the time and the fifth 41%. Now his chance of being back grows game by game, in his projection, your matchup odds and every trade.
- **The 15-game rule is gone.** After 15 games Courtside used to ignore a player's preseason projection. Tested on three real seasons, that made projections worse, right after game 15 most of all. The preseason projection now fades game by game and never drops out.
- **Streamers don't move your season.** A pickup you make for this week counts for this week, so he moves this week's odds, and your rank and playoff odds with them. From the next matchup on, his spot counts as a typical waiver pickup, unless he's better than one. An ordinary streamer leaves your rest-of-season outlook alone.
- **Trades give odds, not just a verdict.** Each side gets one of seven grades, from strong win to strong loss, with the chance the trade helps and a likely range. A small difference is called a fair trade. On 27 made-up points leagues replayed with real games, trades graded a strong win helped 88% of the time and moderate wins 79%.
- **Better odds in category leagues.** A big night lifts points, rebounds and turnovers at once, and the odds now count that. In 18 made-up nine-category leagues replayed with real games, the new weekly odds beat the old ones in every league, and teams given 70 to 80% won 74% of the time.
- **Search from anywhere.** Press **/** or **Ctrl+K** (**Cmd+K** on a Mac) to find any player, team or page.
- **More in Matchups.** See which categories decide the week, which players it turns on, and which free agents would raise your odds most. In a category league, the week's list shows how many categories each team should win.
- **More in Rankings.** Arrows show who moved since a week ago (they start the day after you update), next to each team's recent form, strengths and weaknesses. The rest-of-season ranking is better too: in 18 made-up points leagues replayed with real games, it put 70% of team pairs in the right order, up from 68%.
- **Better pickups.** Add/drop suggestions use an open roster spot or an IR move before asking you to drop anyone, and say who has to go when someone comes off IR. Streaming plans stop at the pickups you have left this matchup.
- **More ESPN leagues read correctly.** Each-category and most-categories leagues are now scored their own way. If your league uses something Courtside doesn't model, such as roto standings, **Overview** and the **League** tab say so.
- **Smaller fixes.** When a trade leaves a team over its roster limit, the player it would miss least is dropped, not always the one with the lowest total. A player you get for nothing never counts against you, and holding an injured one now costs what a pickup in his IR slot would bring. A number of games you set for an injured player now counts down as his team plays. A game that has already started stays with the team it started for, whatever you trade or pick up that night, and a trade that includes a player whose game has started counts from tomorrow. After your league's trade deadline, **Trades** says so.

## In 7.2.2

- **Power rankings show how good a team is right now.** Teams are ranked on this week and the next two, so injuries and returns move them quickly. **Rest of season** sits next to it with its own rank, and a switch above the table orders by either one.
- **An easy schedule no longer moves you up.** The rankings used to count your win-loss record. Now they count how many teams your score would have beaten each week, so losing to the week's top score doesn't sink you. In a test on three real seasons, the new rankings called the next three weeks right more often than the old ones.
- **See what a score is made of.** Select a team for its projection and its season so far, or hover a score for the mix. Overview and the team page show both ranks too.

## In 7.2.1

- **The original Assistant quick questions are back.** Choose **Review completed trades** for lineup impact, votes, and rulings, or **Power rankings blurbs** for a line of friendly trash talk about every team. **Rankings recap** gives you the straight rundown, and suggested follow-ups are still available in your chats.
- **See the details behind each win-chance point.** Hover or tap a point in **Matchups** to see when it was recorded, both teams' win odds, and the score. You can also focus the chart and use the arrow keys.

## In 7.2.0

- **The Assistant matches Courtside.** Light and dark themes carry through the conversation, with easier access to quick questions, settings, and the calculations behind each answer.
- **Pick up a conversation later.** Open **History** to resume or delete a chat. Courtside keeps your 20 most recent conversations for each league on this device.
- **Follow up with one click.** Ask which lineup decision matters most, what a fair counteroffer might look like, or which waiver pickup helps long term. The Assistant carries the current answer into the follow-up.

## In 7.1.0

- **Hold when every offer makes your lineup worse.** Target, Shop, and suggested trades require a projected gain for your team and protect your lineup on the season-average estimate. An empty target search explains when packages cleared the partner's threshold but weakened your team.
- **An assistant that gives you a next move.** Trade answers show a grounded hold, revise, or send decision. They use the actual eligible packages and explain what each team gives up.
- **Better quick questions.** Waivers, matchup plans, injury checks, season outlooks, and rankings get their Courtside calculations before the assistant writes an answer. Weekly streams include their season cost, and matchup forecasts keep win odds separate from projected points.

## In 7.0.0

- **Analyze the package and the lineup.** Trades now shows how comparable the players are and why a package falls outside the finder's limits. Lineup projections, season averages and playoff effects are shown alongside that check.
- **Trade searches keep your selections straight.** Find trades waits for you to submit changed filters. Target and Shop retire old results when you edit the search and explain why a search came up empty.
- **The assistant uses the exact trade or search you opened.** It starts with Courtside's computed results, including the teams and package sizes selected in Trades. The completed-trade review uses actual league trades and votes. Failed questions can be retried from the conversation.
- **Completed trades stay completed on the board.** The board keeps their last evaluation and opens only active proposals for a new analysis.

## In 0.6.11

- **More realistic trade packages.** The finder compares what each player offers above waivers on projections and season averages before testing lineup fit. It accounts for injury availability and gives extra weight to top players, so waiver-level throw-ins and a busier schedule can't make up for a big talent gap.
- **Better candidates for both teams.** Two-team suggestions and three-team rotations prioritize deals where every team has a stronger reason to trade.
- **Tighter offers and asks.** A targeted search can come back empty. The closest alternatives are comparable packages that narrowly missed the partner's lineup threshold.

## In 0.6.10

- **Win chance by day.** **Matchups** now shows how a matchup's odds moved through the week. A chart tracks your chance to win, and a row for each day gives both teams' odds going into that day's games ("Tue, Oct 20: 55% to 45%"), how much they moved since the day before, the score at that point and when Courtside saved them. During the week it ends with **Now**, the simulation at the top of the page. Once the week is over it ends with **Final**: who won.
- **Past weeks too.** Pick a finished week and select any row of its results to see how that matchup's odds moved. Your own matchup is picked when the page opens.
- **Starts now.** Courtside can't work out afterwards what its odds were on an earlier day, so it now saves every matchup's odds each time it refreshes your league. Weeks before this update have none, and a day Courtside stayed closed says **Not refreshed**. Open it once a day, before the games if you can, to fill in every day.

## In 0.6.9

- **Next week is one week, not two.** Courtside thought ESPN's Matchup 7 ran two weeks, Nov 30 to Dec 13, because the NBA Cup leaves both weeks short on games. ESPN keeps them apart: Matchup 7 is Nov 30 to Dec 6 and Matchup 8 is Dec 7 to 13. Courtside now does too, so next week's projected points and win odds cover 7 days instead of 14.
- **The rest of the calendar matches ESPN.** The one two-week regular-season matchup is now Matchup 18, Feb 15 to 28, around the All-Star break, and Matchup 19 is Mar 1 to 7. The playoffs run Mar 8 to 21 and Mar 22 to Apr 4, since ESPN's season ends a week before the NBA's. Before, every matchup after Matchup 6 was a week off, and the final round ran to Apr 11.

## In 0.6.8

- **Projected points are labeled as projections.** The big points-per-game number on **Players**, **My Team** and **Trades** is what Courtside expects a player to average from here on, but the column just said **FP/G**, so it looked like the points he actually has. It now says **Proj FP/G**. What he has actually averaged this season is the **Season** column, and it matches ESPN.
- **Clearer definition.** Hover over **Proj FP/G** (or open the **Glossary**) and it now says the number is a forecast and points you to **Season** for his real average.
- **Newer building blocks.** Courtside's screens are now built with the latest versions of the tools behind them. Nothing should look or work differently.

## In 0.6.7

- **Trade ideas the other manager might actually take.** Suggested trades used to be allowed to cost the other team a little, and the ones that helped you most came first. So the list filled up with deals the other manager would turn down. Now a trade is only suggested if the other team doesn't lose points on it.
- **Judged on what they see on ESPN too.** Courtside's projections expect some players to improve, like rookies still finding their role or a player back from injury after a game or two. The other manager only sees season averages. So every suggestion now also has to work for them on those averages, and you can't look like you're losing more than a sliver on them either. A player averaging well below his projection is no longer offered as if he were worth the projection.
- **The best player in the deal has to be matched.** Each team now gets back a player within 10% of the best one it sends, by season average. No more two good players for one star the other team would never give up.
- **Both sets of numbers on Trades.** The partner column now shows the change on season averages ("+0.5% avg") under Courtside's projected change. The trade analyzer adds a line on how the trade looks on the season averages for both teams, and the assistant uses the same rules when it looks for trades.
- **Fewer, smaller suggestions.** Trades that are fair to both teams don't swing a season much, so you'll see fewer ideas and smaller gains than before. That's expected: the old, bigger numbers came from trades nobody would accept.

## In 0.6.6

- **Look back at past weeks.** The **Week** picker on **Matchups** now lists the weeks already played too, marked **final**. Pick one to see every matchup's final score, with the winner in bold, the margin and a line on how your week went ("You beat Team Tacos, 1,412.5 to 1,358.0."). Once the season is over, the page opens on the last week's results instead of saying the season is over.
- **Fewer "Refresh failed" messages.** When ESPN didn't answer for a few seconds, for example while Wi-Fi reconnected after your laptop woke up, the whole refresh failed. Courtside now keeps trying for about 30 seconds before it gives up.
- **It tries again in 5 minutes.** A refresh that still doesn't work is tried again 5 minutes later, then after 10, 20 and 40 minutes, then every hour as usual. Before, a failed refresh could sit there for most of an hour. If you quit Courtside in the middle of a refresh, it now finishes the job as soon as you open the app again.
- **Calmer about it.** The top bar now says **Couldn't refresh · trying again in 4 min** with an amber dot, and the league keeps showing the data from the last refresh. Hover over it to see what went wrong, in plain words like "Couldn't reach ESPN: it took too long to answer." A pop-up only appears when you press **Refresh** yourself, not every time a background refresh misses.

## In 0.6.5

- **See when a star sitting lifts a bench player.** Since 0.6.3 Courtside has projected role and bench players higher on nights a teammate who takes a big share of the team's points is out, but nothing said so. Now the player card shows a **Teammate out** note, for example **+12% for the next 7 days**, with who's sitting and for about how many games. On **Players** the same thing shows under the name ("+12% · Embiid out"), so free agents worth a short-term pickup stand out. It works the other way too: a player who filled in shows **Teammate back** with a small drop once the star returns. Only changes of 3% or more are shown; the projections themselves are the same as in 0.6.4.
- **No more "Courtside is damaged" on a Mac.** The Mac app never had a real code signature: the tool that builds it quietly skipped that step every time. Macs can live with that only until something looks closely, and then they say **"Courtside is damaged and can't be opened"**, which some of you saw again after updating. The Mac app is now properly signed (the free kind, without a paid Apple certificate), and every release checks the signature before it's published.
- **Updates check the download first.** Before a Mac installs an update, Courtside now checks the new copy's signature too, so it never swaps in a copy macOS would refuse to open. Your current Courtside stays until the new one checks out.
- **Saw "damaged" after updating?** Click **Cancel** (not Move to Trash), download **Courtside-<version>-mac-arm64.zip** below (0.6.5 or newer) and follow **Install on a Mac**, Terminal command included. Your leagues stay. That should be the last time; from 0.6.5 on, updates install themselves again.

## In 0.6.4

- **NBA games are live.** While a game is on, the **NBA games** panel on **Overview** shows its score with the quarter and clock ("Q3 4:12", "Halftime"), updated every 30 seconds. Before, a score only changed when the predictions were published again, a few times a day, so it could be hours old.
- **A live chance to win.** A game that's on shows a **live** tag and each team's chance from here, worked out from the score, the time left and the game model's pregame odds. It starts at the pregame odds and moves with the game. The pregame pick is still shown beside it, and **right** or **wrong** is still judged on that pick.
- **Fresher odds before tip-off.** Predictions are now updated every hour from 5 to 10 p.m. Eastern as well as at 10 a.m. and 2 p.m., so late injury news is counted before most games start.
- **The panel wakes up at tip-off.** It checks again when a game is due to start, so the score shows up without waiting up to 10 minutes.

## In 0.6.3

- **When a star sits, his teammates' projections go up.** If a player is listed as out, Courtside now projects his teammates higher on the days he misses, the bench players most. In four past seasons, teammates scored about 9% more on nights the team's best player sat: about 12% for players in 12-20 minute roles and about 7% for starters.
- **And back down when he returns.** A player who has been filling in for an injured star is projected a little lower once the star is back, but not all the way, because fill-ins keep part of the role.
- **More accurate overall.** Tested on three past seasons, the change made week-by-week projections more accurate in every season. Games with a teammate out had been projected about 6% too low. Now they're within 1%. Lineups, matchup odds, rest-of-season values and add/drop advice all use it.

## In 0.6.2

- **Votes are only on trades that went through.** The **League vote** panel now lists just the trades that happened: real trades from ESPN, and board posts that have since gone through. Proposals and trade ideas can't be voted on until they happen.
- **No more votes from the trade analyzer.** **Start a league vote** is gone from **Trades > Analyze**. Votes that 0.6.1 started there are hidden. Votes already cast on real trades stay.
- **NBA games moved.** On **Overview**, the **NBA games** panel now sits on the left, under **Power rankings** and above **Best add/drop moves**.
- **A much bigger daily accuracy check.** Courtside's check on AWS now uses the app's full 10,000 simulations per matchup, and every run adds new practice leagues for the weeks played so far instead of replaying the same ones. Through the week that grows to thousands of leagues, so the accuracy numbers get steadier. This measures how accurate the win odds are more precisely. It doesn't change the odds themselves.

## In 0.6.1

- **Everyone can vote on trades.** A new **League vote** panel under **Trades > League board** lists every real trade, every board post and every trade someone has put to a vote. Anyone in the league can vote **Fair** or **Not fair**, and everyone sees the count. Click your vote again to take it back. Each app gets one vote per trade.
- **Put any trade to a vote.** After you evaluate a trade on **Trades > Analyze**, choose **Start a league vote**. The trade and Courtside's numbers for it show up in everyone's League vote panel, without posting it to the board.
- **Votes are opinions.** Like the admin's rulings, they don't change Courtside's numbers or verdict, and nothing happens on ESPN. Voting needs an internet connection, and everyone needs this version to see the votes.
- **The assistant has a trade analyzer.** A new **Trade analyzer** quick question goes through the league's trades: who won each by the numbers, how the league voted, and how you should vote. You can also ask it about the votes in your own words.
- **Sort from lowest to highest.** On **Players**, click a column you've already sorted by to flip it, so the lowest come first. The rosters on **Trades** (FP/G and ROS) and the **Team** roster now sort the same way: click a column for highest first, again for lowest first, and a third time to go back.
- **The daily accuracy check is eight times bigger.** It now plays 256 practice leagues a day on AWS, up from 32.

## In 0.6.0

- **NBA games on Overview.** A new **NBA games** panel shows today's games with the team Courtside's game model picks, its chance to win, the predicted score, the main reason behind the pick, and who is out. When tomorrow has games too, a button switches to them. Once a game starts the panel shows the score, and a finished game says whether the pick was right.
- **How good the picks are.** The model is separate from the fantasy projections. It uses team strength, season and recent efficiency, rest, home court and who is available. On 7,393 past games it hadn't seen, it picked the winner 67% of the time, against 65% for team strength ratings alone and 55% for always taking the home team. It hasn't been compared with betting lines and isn't meant for betting.
- **The odds are from before tip-off.** Predictions are updated four times a day, at about 10 a.m., 2 p.m., 5 p.m. and 8 p.m. Eastern (an hour later once the clocks change in March), with ESPN's injury report at that time: players listed as out are counted out, day-to-day players are counted as playing. A game that has started keeps its last prediction from before it began.
- **It needs the internet.** The predictions come from a small file Courtside publishes, so the panel is hidden when that file can't be read or there are no games.

## In 0.5.12

- **The player panel's buttons are no longer under the window buttons.** On Windows, the panel that opens when you click a player started at the very top of the window, so **What to ask for**, **What to offer**, **Ask AI** and the panel's close button sat under the window's minimize, maximize and close buttons, where they were covered and couldn't be clicked. The panel now starts just below the top bar.
- **Dialogs stay below the top bar too.** A tall dialog, such as What's new on a small or zoomed-in window, now stops short of the top bar.

## In 0.5.11

- **Breakouts.** A new **Breakouts** tab lists the players most likely to have a breakout season: fantasy points per game up by 5 or more over last season, to at least 20. Each player has a chance set before the season, the evidence behind it (minutes, usage, efficiency, age and experience, ESPN's projection), the FP/G that would make it a breakout for him, and how his season is going. A player already past that line over 8 or more games is marked **on pace**. Filter to free agents to find the ones you can still add. It was checked on five past seasons it hadn't seen: it ranked breakouts better than ESPN's own projected gains in all four seasons that have an ESPN projection to compare with, and players it gave a 20–35% chance broke out 26% of the time.
- **Playoff and title odds keep the points already scored.** The season simulation gives every team a good or a bad run for the rest of the season, and it was applying that run to points already on the board. Late in a week, or on a Monday before ESPN posts the results, a team that had finished a week 100 points ahead still lost it in 30% of the simulated seasons. Now only the points still to be played can change. Projected records, playoff and title odds, and a trade's odds before and after all come from that simulation.
- **Title odds follow the real bracket.** During the fantasy playoffs Courtside used to seed and replay the whole bracket from the start, so a team already knocked out could still show title odds. Once ESPN sets the bracket, the odds now start from where it stands: the teams still in it, the games as paired, and the results so far. This is tested on practice brackets; the first real one comes in March.
- **A refresh can't get stuck.** If something went wrong after Courtside read your league from ESPN, the league stayed on "refreshing" and kept showing old data until you restarted the app. It now reports the error and tries again at the next refresh. A change in the format of ESPN's injury report or news no longer stops a refresh either.
- **Players still listed as out stay out.** A player listed OUT whose expected return date had already passed was projected to miss no games. He now gets the usual number for his status (4 games for OUT), or what his injury note says.
- **Category leagues: double-doubles and triple-doubles add up.** The Matchups simulator counted at most one a week for a whole team, so those categories nearly always came out tied. Each player can now get one a game.
- **Courtside's engine only answers this computer.** The part of Courtside that runs in the background could be reached by a web page built to look for it. It now refuses any request that isn't addressed to this computer. Nothing you do changes.
- **Smaller fixes.** Two trade searches running at once can't trip each other up, and a league file keeps its schedule settings and says what is wrong when it can't be read.

## In 0.5.10

- **The Admin tab now reaches whoever runs the league.** In 0.5.9 a copy of the league that came from an invite code could never be the admin's, so some admins never saw the tab. Whoever runs the league now enters their admin code under **League admin** on the **League** tab, and the tab appears right away. Nobody else needs to do anything.
- **Limit messages use Eastern time.** The AI assistant's and the rulings' daily limits now say when they reset in Eastern, at 7 p.m. in winter and 8 p.m. in summer, in place of midnight UTC.

## In 0.5.9

- **League admins can rule on trades.** League admins get a new **Admin** tab to rule trades fair or not fair, with Courtside's numbers beside each one. Everyone sees those rulings under **Trades > League board**, labeled as the admin's call; they don't change Courtside's numbers or anything on ESPN. If the admin's own projection changes went into the numbers shown with a ruling, it says so.
- **A balanced trade says why.** The trade page used to call a trade **balanced** and leave you to work out why from the tables. It now says so in a sentence: the gap in fantasy points per game and the games left for a plain 1-for-1, and roster spots for anything with drops, pickups or more players.
- **Projections line up better across years in the league.** Players from their seventh year on have run 2–4% under projection in nearly every season, so their minutes are now projected a little lower. Younger players improve through a season, by 15% for a rookie from game 20 to game 60 and by less each year after, so their projections now start a little lower and climb. Over the last three seasons, the average gap between projected and real scoring across experience groups fell from about 4% to about 2%, and rest-of-season projections got slightly more accurate. Third-year players still run about 4% low.
- **Weekly and playoff odds barely change.** 300 practice leagues played out each way on AWS, with the old and new projections, against the same real results. Win odds and playoff odds held steady overall: a little better in 2025-26 and a little worse in 2023-24. Real weekly scores ran 2.3% under projection before and 1.4% now.
- **The daily accuracy check gets a second try.** It also runs at 6:30 p.m. Eastern, in case the morning run failed.

## In 0.5.8

- **The app itself is the same as 0.5.7.** Nothing you see or use changes.
- **The daily accuracy check runs in the cloud.** Every morning Courtside's matchup simulator is checked against this season's finished weeks: 32 practice leagues play each week with the app's own projections, the real box scores decide every matchup, and the win odds and score ranges are scored against what really happened. That check ran on one home computer, so a morning it was asleep or switched off went unchecked, as on November 1. It now runs on AWS at 7:30 a.m. Eastern every day. The first check, on week 1, found the 80% score ranges held 85% of real scores.

## In 0.5.7

- **Second-year players are projected to grow into their roles.** Over the last three seasons, second-year players played about three quarters of their usual minutes in their first game, under half if they were coming off a small rookie role, and took about 10 games to climb back. Courtside read those short minutes as the role they'd keep, so after 3 to 10 games it projected their rest of the season about 8% below what they went on to score. Their early minutes now count toward the role they grow into, and the next few games of one still working into the rotation are projected lower. Second-year players projected for starter's minutes (28 or more a game) are unchanged. Rest-of-season projections for second-year players are about 3% more accurate.
- This season is a few games old, so it already shows for second-year players in small roles, whose first games still count in their projections.

## In 0.5.6

- **Lose-lose only when someone really loses.** The **Fit** label called a trade **lose-lose** (or **win-win**) whenever both teams moved the same way, even by a tenth of a percent, while both verdicts said **neutral**. Now a trade where no team gains or loses 1% or more is **balanced**, whichever way the small changes point, and **win-win** or **lose-lose** means at least one team moves 1% or more. The **Fit** column in **Find trades**, **Target a player** and **Shop a player** and the trade analyzer all use it.
- **Target a player says when a player isn't worth it.** Offers are listed by whether the other team should accept them, so sometimes every one of them costs your team points too. When even the best offer does, the **Best offer** box turns into a warning and says why that usually happens: positions you're already deep at, games on the same nights as your starters, or a roster spot you'd have to give up.

## In 0.5.5

- **Opening-week projections match players' first games.** Players start a season below their usual level: over the last three seasons they scored about 9% below it in their first game, 7% in games 2 and 3 and 3% through game 8, then settled. Courtside projected those games at the full season level, so opening-week projections ran 6–11% above what players really scored. Each player's first few games of the season are now projected lower, and opening-week projections land within about 3% of what players scored.
- **A slow first week doesn't drag a player down.** The fewer minutes players get in their first games count as part of that opening dip, not as a smaller role, so his projection for the weeks after isn't marked down for it. Rest-of-season projections come out a little more accurate.
- **Players back from an absence start below their level too.** A player's first game back after missing time ran below his projection, by more the longer he was out: about 4% after one game missed, 11% after three or four, 17% after 10 to 19 and 25% after 20 or more, and the longer absences took a few games to wear off. Players whose season starts late, mostly after an injury, scored a third below their projection in their first game. Their first games back are now projected lower, by the length of the absence, and those games' short minutes don't mark down his projection for the weeks after.
- **Healthy players are expected to play their team's first games.** At the start of a season, with the injury report fresh from training camp, healthy players sit even fewer games than later on: this season, all 90 players on our league's rosters that ESPN listed as active before their team's opener played it. Their chance of sitting a team's first few games is now lower.
- **Early-season score ranges fit.** The Matchups page's 80% range for week 1 held only 65% of real scores, because opening-week projections ran high. With them on target, the ranges for the first two weeks turned out too wide instead: they held 90% and 86% of real scores, and early win odds were too close to 50/50. Early in a season whole rosters don't run hot or cold together the way they do later, so that part of the range now grows in over the first weeks. The ranges hold 82% and 78%, and weekly win odds are a little more accurate.
- **Rookies are projected to grow into their roles.** Over the last three seasons rookies played about half their projected minutes in their first game and took around 20 games to settle in. Courtside read those short early minutes as the role they'd keep, so after 10 games it projected their rest of the season about 10% below what they went on to score. Their early minutes now count toward the role they grow into, and the next few games of a rookie still working into the rotation are projected lower. A rookie already playing big minutes keeps his minutes. Rest-of-season projections for rookies are 4–7% more accurate.
- This season is already under way, so most players are past most of the games this changes. It mostly shows for rookies, who are still early in their climb, and for players who haven't played yet, such as those coming back from an injury. From next October it shows in full.

## In 0.5.4

- **xFP data on time every morning.** The daily file of NBA.com tracking data behind xFP and Luck was published with an AWS sign-in that runs out after 12 hours, so on October 31 it went out at 11:12 a.m. instead of 8:00. It now has its own AWS key that doesn't run out. When the file is late, Courtside fetches the missing day from NBA.com itself, so nothing was lost.
- **Healthy players are expected to play their next few games.** Each player's chance of sitting out used to be his miss rate for the whole season, about 24% for rotation players. But most injuries that would keep a player out in the next few days are already on the injury report: over the last three seasons, healthy rotation players missed only 8% of their next two games. A healthy player's chance of missing his next game is now 30% of his season rate, rising back to the full rate over about 9 games. Players coming back from an injury keep the season rate. Weekly projections no longer shave games off healthy starters, so projected team scores rise about 9%: they ran about 6% below real scores and now land about 2% above.
- **No extra minutes for a team's injuries.** Projections used to scale each NBA team's healthy players toward 236 minutes a game, so that an injury handed out playing time. Checked against 28,526 player-games from the last three seasons, projections were on target without that step and about 7% too high with it for the players it raised the most. Teammates' recent games already show who picks up the minutes, so the step counted it twice. It's gone.
- **Score ranges you can trust.** The 80% range on the Matchups page now holds the real score 80% of the time, where before it held 69%. Ranges are about 6% wider.
- **Better weekly win odds.** Courtside's simulator was checked against 18,240 real weekly matchups from the last three seasons, run on AWS Lambda, and its settings now match how much scores really swing from week to week. Win odds move about 5 points either way on average, with no overall shift toward or away from 50/50.
- **Playoff and title odds are less extreme.** They used to be far too sure: a team shown at 98% now shows about 92%, 83% about 68%, and 2% about 6%, much closer to how often teams like that really made it. Draft-day odds are still a little too sure.
- **Powered by AWS.** The bottom of the league list says so now. Hover it to see what runs there: the daily NBA.com tracking data is published on Amazon S3 and CloudFront, and the simulations are tested at scale on AWS Lambda and re-checked there every morning against this season's results.

## In 0.5.3

- **A title bar that matches Courtside.** On Windows, the white title bar and the File, Edit, View, Window, Help menu bar are gone. Courtside's own top bar is now the title bar, in the dark or light theme, with the minimize, maximize and close buttons at its right end. Drag it to move the window and double-click it to maximize. The menus open from the **☰** button at the left. On a Mac, the top bar leaves room for the window buttons and moves the window when you drag it.
- **What's new.** The first time Courtside opens on a new version, it shows what changed since the version you had, like this list. To see it again, or any earlier version, click **What's new** at the bottom right or choose **Help > What's new in Courtside**.
- **An injured player's IR spot ends when he comes back.** A team with a player on IR was projected to play him and everyone else for the rest of the season, a player more than ESPN allows. Now, the day he's back, a full team drops its weakest player from then on. This mostly shows in trades for injured players: one that looked 64 points a week better comes out at about 10. The trade's calculation names the player dropped and the date.
- **Add/drop never suggests dropping your IR player.** Dropping him frees only the IR slot, which a healthy pickup can't take, so ESPN wouldn't allow the move.
- **Finished games stop counting.** Once a player's game tonight is over, nothing more is expected from it: a player who sat or played short minutes no longer gets the rest of a game that already ended.
- **Pickups play when they can.** A player on waivers counts only the games after his claim clears (the **Streaming** table marks him **waivers**), and the player you'd drop for him keeps playing until then. A free agent can't join a game that has already tipped off.
- **Playoff odds by win percentage.** In a league with an odd number of teams, a team with more byes plays fewer games. Seeding now goes by win percentage instead of total wins, so those teams' playoff odds aren't marked down for it.
- Courtside refreshes your league when it starts on 0.5.3, to read each team's tip-off times and when waiver claims clear.

## In 0.5.2

- **xFP/G and Luck on your roster.** The team page's **Roster** tab now has the **xFP/G** and **Luck** columns from **Players**, next to **Last 10**, so you can see at a glance which of your players are running hot (sell-high) or cold (buy-low). Point at either label for what it means. On a narrow window they hide, like the other extra columns.
- **Team luck on Power rankings.** A new **Luck** column: how many points a week each team's players have been scoring above or below what their chances were worth, counted as often as its best lineups will start them. A team well above zero is likelier to cool off. Select a team for who it comes from, like "hottest Fred VanVleet +22, coldest Caleb Wilson −24".
- **Fairer xFP for rebounds.** NBA.com's rebound counts changed during last season, so xFP expected about 27% more rebounds than anyone was getting. Almost every player looked unlucky, and rebound projections ran high. Expected rebounds, assists, steals, blocks and free throws are now scaled to this season's league totals, the way shots already were. Projections come down a little, about 15–25 points a week per team, and Luck now averages out across the league. Courtside refreshes your league when it starts on 0.5.2, so this applies right away.

## In 0.5.1

- **xFP and Luck show up right after updating.** 0.5.0 added them, but until the next hourly refresh Courtside kept showing the league data the old version had saved, which has none. Now Courtside refreshes your league as soon as it starts on a new version. The projections, power rankings and win odds are recalculated with xFP too.
- **Trades no longer drop a player for no reason.** A team with a day-to-day player still in its IR slot looked one player over the limit, so every trade it made dropped someone (in one 2-for-2, Joel Embiid, about 50 points a week). That player now keeps his IR spot, for every team. And an injured player you get in a 2-for-1 now goes in your empty IR slot instead of costing you a drop, as he would in ESPN.
- **Against today's roster.** A trade's **Change per week** compares each team with picking up free agents for any player who projects below one, so the two sides don't add up to zero. Each side now also shows the change against its roster as it is, and the calculation explains the difference. Point at the label for more.
- **Projected records add up.** The **Proj.** record on **Power rankings**, **Overview** and the team page always adds up to the team's games. In a league with an odd number of teams someone sits out every week, so teams with more bye weeks play fewer games: point at the record to see its games and byes.
- A week that's over but has no result yet is no longer left out of the projected record and the playoff odds.

## In 0.5.0

Advanced stats, powered by AWS.

- **xFP: what a player's chances were worth.** Courtside now reads NBA.com's player tracking: every shot and where and how it was taken, every pass that led to a shot, every rebound chance, deflection and contested shot. From those it works out **xFP/G**, the fantasy points per game his chances were worth, and **Luck**, how far his real scoring is above or below that. A player scoring 45 FP/G on chances worth 38 has **+7.0** luck: he's been hitting more than usual, a sell-high candidate. One at −7.0 is a buy-low.
- **xFP/G and Luck columns on Players.** Click **Luck** to sort: the players running hottest come first. Point at either label for what it means.
- **Advanced stats on the player card.** Points, made shots, threes, free throws, assists, rebounds, steals and blocks per game, as they happened next to what his chances were worth, with the gap for each.
- **Steadier projections early in the season.** A hot or cold start now counts for less: before this season's games are added in, each stat moves part of the way toward what the chances were worth. Tested on the last three seasons, rest-of-season projections came out 2.5–3.3% closer to what players went on to score.
- **Powered by AWS.** The tracking data is published once a day to Amazon Web Services (S3, served by CloudFront), and every copy of Courtside downloads that one small file instead of asking NBA.com on each refresh. If the daily file is ever late, Courtside goes to NBA.com directly like before.
- The **Glossary** has a new **Advanced stats** section.

## In 0.3.5

- **Results of the weeks already played.** **Projected points by week** on **Power rankings** used to start at the current week. Now it starts with the weeks already played, marked **final**: each team's final score with a **W** or **L** next to it (in **Win odds**, the opponent and the result). The **Avg** column averages the real scores for those weeks.
- **Updates install the newest version in one go.** If a new version came out while an update was already downloaded and waiting, Courtside installed the older one and you had to update again (0.3.2 to 0.3.3, then 0.3.3 to 0.3.4). Now it keeps checking while an update waits, and **Update now** looks for a newer one first and installs that instead, with one restart. Starting with the next update after this one.
- **Update now runs once.** Clicking it again, or the version label, while Courtside is restarting no longer starts a second install. The popup says when Courtside will restart on its own once a newer download finishes.

## In 0.3.4

- **Every number explained.** Labels with a dotted underline now show what they mean when you point at them: **FP/G**, **± game**, **ROS**, **Over repl.**, **80% range**, **Swing**, **Power score**, a trade's **verdict** and **Fit**, and the rest. For example, **80% range** is where a team's score lands in 80% of the simulated matchups: one time in 10 it's lower than the first number, one time in 10 higher than the second.
- **Glossary.** A new **Glossary** tab (top right, next to Methodology) lists every term in plain English, grouped by page.
- The matchup simulator says **80% range** instead of just "80%".
- **A more modern look.** Rounded cards with a soft shadow, pill-shaped tabs and filters, rounded buttons, boxes and bars, and a player card that slides in with rounded corners. Same layout and numbers, in both the dark and light themes.

## In 0.3.3

- **Last season stops counting after 15 games.** Once a player has played 15 games this season, his projection comes from this season's games only: points, rebounds, minutes and everything else. Before, last season's stats kept pulling on it well into the season, so a breakout (or a slump) took a long time to show up. The player card says when last season no longer counts.
- **This season's stats on the player card.** The per-game box now shows a **This season** row (minutes, points, rebounds, assists, steals, blocks, turnovers, threes, FG% and FT%) right under the projection, so you can see how a player is actually doing next to what Courtside expects.
- **Trade labels say who comes out ahead.** The trade analyzer used to call almost every trade **balanced**, even when one team's verdict was disadvantageous. Now it's **balanced** only when neither team gains or loses more than 1%, **win-win** or **lose-lose** when both teams gain or both lose, and otherwise names who it **favors**. The **Fit** column in **Find trades**, **Target a player** and **Shop a player** uses the same labels.

On a Mac this is the first update that installs itself: click **Update now** in the popup.

## In 0.3.2

- **Macs update themselves.** No more going back to GitHub and running the Terminal command for every new version. Starting with the version after this one, a Mac downloads updates in the background the way Windows does, and the **New update released** popup offers **Update now**: click it and Courtside reopens on the new version a few seconds later, leagues and all. Or click **Later**, and it installs the next time you quit Courtside. The Terminal command was only ever needed because macOS flags apps downloaded in a browser; Courtside's own downloads aren't flagged.
- **One last manual update.** 0.3.1 and older can't do this yet, so get 0.3.2 the old way, Terminal command included (see **Updating on a Mac** below). It's the last time.

## In 0.3.1

- **Pick both teams in a three-team trade.** On **Find trades > 3 teams**, picking a team under **Including** now shows a second **and** menu. Leave it on **Any team** and Courtside tries every other team as the third, or pick one to only see rotations between you and those two teams, in both directions. Leave **Including** on **Any two teams** to search the whole league as before.

## In 0.3.0

A big trades update: two new ways to find deals, and trade math that matches how real managers trade.

- **Shop a player.** A new tab on **Trades** for when someone wants your player but won't make an offer. Tick up to 3 of your players, pick the team that wants them (or any team), and Courtside lists what you can fairly ask for: packages of their players that are fair to both teams, the most you can get first. Say a league mate keeps asking about your Jamal Murray: pick their team and you'll see which of their players (a Stephen Curry, say) is a fair return. Open it from your own player's card with **What to ask for**, or ask the assistant "what should I ask for ...".
- **Find three-team trades.** **Find trades** has a **3 teams** option. It searches rotations where you send a player to one team, that team sends one to a third, and the third sends one back to you, and lists the ones that help you without either other team losing more than 0.4%. **Analyze** opens any of them in the three-team analyzer. The assistant can search these too.
- **More realistic trade math.** Trades no longer get credit for things you could do on waivers. Before, almost any 2-for-1 scored about +80 points a week for the team getting two players, because it filled an open roster spot, and offers like three bench players for Giannis looked like a win for both teams. Now each team's open spots are filled from free agents before the trade is compared, pickups are the third-best free agent and down (the best go fast), getting an injured player doesn't open an IR spot, and a player who projects below a free agent counts as one. Every trade tool and the assistant use the new math.

## In 0.2.9

- **Three-team trades.** On **Trades > Analyze**, switch to **3 teams** to work out a multi-team deal. Tick the players each team gives, then pick which team gets each one in the **To** column. Every team gets its own result (points per week, rest of season, playoff and title odds) and its own math, and the players table shows where everyone ends up, including free agents picked up to fill an open spot. You can post three-team trades to the **League board** and ask the AI assistant about them too. (ESPN only takes two-team trades, so you'd make the deal there as two trades.)

## In 0.2.8

- **Target a player.** A new tab on **Trades**: tick up to 3 players on another team and Courtside tells you what to offer for them. It tries every offer of 1, 2 or 3 of your players, simulates the best ones for both teams, and lists the ones that team should accept, best for you first. If nothing works, it shows the offers that came closest. Open it from any player's card on another team with **What to offer**, or ask the assistant "what should I offer for ...".
- **3-for-3 trades.** **Find trades** has a new **3-for-3 only** package.
- **Better 2-for-2 suggestions.** Find trades used to shortlist only swaps of exactly equal value, which barely changed either team: the best 2-for-2s added under half a point a week. It now aims for trades the other team still accepts. In a 10-team test league the best 2-for-2s (and 3-for-3s) now add about 4 points a week, and 1-for-1s a bit more than before.

## In 0.2.7

- **Live during games.** While NBA games are on and Courtside is open, it refreshes from ESPN every 3 minutes, and the status bar shows **Live**. Your matchup score and a new **Today** column on the **Team** page (each player's fantasy points so far today) keep up as the games go. Projections, Season and Last 10 wait for tonight's games to finish and take them in the next morning, so a game at halftime no longer reads as a quiet full game.
- **"New update released" popup.** Courtside now checks for new versions every 15 minutes instead of every 4 hours, and pops up as soon as one is out: **Download now** on a Mac, **Update now** on Windows once it's downloaded (a few seconds). You'll see it starting with the version after this one.
- **Teams instead of "1 member".** Everyone runs Courtside on their own computer, so league mates who join with your invite code never show up on yours, and the app always said "1 member". The status bar, the **League** page and **Your leagues** now show how many teams the league has. The League page also drops the "Courtside member" column, which said "unclaimed" for every team but yours.

## In 0.2.6

- **Find trades shows 1-for-1 and 2-for-2 by default.** No more lists full of 2-for-1s: the default **Package** is now "1-for-1 and 2-for-2", and the assistant's trade ideas are even trades too unless you ask for 2-for-1s. Uneven packages (give 2 get 1, give 1 get 2, any size) are still in the **Package** menu.

## In 0.2.5

- **Find trades: 2-for-2 means 2-for-2.** The **Package** option that used to say "Up to 2-for-2" is now **2-for-2** and lists only trades with exactly two players each way, instead of filling up with 2-for-1s. **1-for-1** and **2-for-2** now list up to 12 trades (they stopped at 6). For 2-for-1 deals, pick **Give up to 2, get 1**.

## In 0.2.4

- **Power rankings count this season's record.** The power score used to be projection only. Now your record counts for the share of the regular season already played, and the projection counts for the rest: in week 1 it's all projection, halfway through it's half each, and by the last week it's almost all record. Hover a team's power score to see the mix.

## In 0.2.3

- **Projected points by week** for every team on Power rankings, with a **Win odds** toggle.
- **Projections start at 2024-25**, and each player's last 10 games of 2025-26 count until this season has enough games.
- **The top bar shows your version** and whether it's up to date; click it to check now.
- **Update checks at least once a day**, including when your computer wakes up.

Already on 0.2.0 or later? On Windows this update installs itself: restart Courtside when it asks. On a Mac, follow **Updating on a Mac** below.

## Install on Windows

1. Download **Courtside-Setup-<version>.exe** below and double-click it.
2. Windows may say "Windows protected your PC", because the installer isn't code-signed (that needs a paid certificate). Click **More info**, then **Run anyway**.
3. Click through the installer. No administrator password and no Python are needed.

Start Courtside from the Start menu or the desktop shortcut. To remove it, use **Settings > Apps > Courtside > Uninstall**.

**Updates are automatic from now on.** Courtside downloads new versions in the background and asks you to restart; if you don't, it updates the next time you close it. Your leagues stay. (Coming from 0.1.0? Install this version once by hand. After that you won't need this page again.)

## Install on a Mac (Apple Silicon: M1 or newer)

The Mac app isn't signed with a paid Apple developer certificate, so macOS makes you approve it once. Courtside needs macOS Sonoma (14) or newer. These steps are written for macOS Sequoia (15) and later.

### 1. Download and unzip

1. Download **Courtside-<version>-mac-arm64.zip** below.
2. Open **Downloads** in Finder and double-click the zip. A **Courtside** app (basketball icon) appears next to it.

### 2. Move it to Applications

1. Click the Finder icon in the Dock, then press **Cmd + Shift + A** (or choose **Go > Applications** in the menu bar). The Applications folder opens.
2. Open a second Finder window with **Cmd + N** and go to **Downloads** with **Cmd + Option + L**.
3. Drag **Courtside** from Downloads into the Applications window. If it asks to replace an older Courtside, click **Replace**. Your leagues are stored separately, so they stay.

Don't see Applications in the Finder sidebar? Choose **Finder > Settings**, open the **Sidebar** tab and tick **Applications**.

### 3. Let macOS open it (first time only)

1. Open **Terminal**: press **Cmd + Space**, type **Terminal** and press **Return**.
2. Copy this line, paste it into Terminal with **Cmd + V** and press **Return**. Nothing prints if it worked.

   ```
   xattr -cr /Applications/Courtside.app
   ```

3. Open Courtside from Applications, or press **Cmd + Space**, type **Courtside** and press **Return**.

Why this step? macOS flags apps downloaded in a browser, and for apps without a paid Apple signature it says **"Courtside is damaged and can't be opened"** with **Cancel** and **Move to Trash**. It isn't damaged. Click **Cancel** (never Move to Trash) and run the command above; it clears the download flag.

**If you see a different message:**

- **"Apple could not verify 'Courtside' is free of malware"** with **Done**: click **Done**, open **Apple menu > System Settings > Privacy & Security**, scroll down to **Security**, click **Open Anyway** next to Courtside and enter your Mac password. Open Courtside again and click **Open Anyway**. (Right-click > Open no longer works for this since macOS Sequoia.)
- **"Terminal would like to modify apps on your Mac"**: click **Allow**, then run the command again.
- **"Operation not permitted"** in Terminal: open **System Settings > Privacy & Security > App Management**, turn on **Terminal**, quit Terminal (**Cmd + Q**), reopen it and run the command again.
- **"No such file or directory"** in Terminal: Courtside isn't in Applications yet. Go back to step 2.
- **"You can't open the application because it is not supported on this type of Mac"**: this build is for Apple Silicon (M1 or newer) only. Intel Macs aren't supported yet.
- It shows **"Starting the projection engine…"** and then **"Courtside could not start"**: run the Terminal command from step 3 again and reopen Courtside. If it still fails, the details are in `~/Library/Application Support/Courtside/logs/engine.log`.

To keep Courtside in the Dock, right-click its icon while it's open and choose **Options > Keep in Dock**. You can delete the zip from Downloads afterwards.

### Updating on a Mac

From 0.3.2 on, Courtside updates itself. It checks every 15 minutes while it's open and downloads a new version in the background; then a **New update released** popup offers **Update now**, and the version label in the top bar says the new version is ready (for example **0.3.3 ready**). Click either one and Courtside reopens on the new version, or it installs the next time you quit Courtside. Your leagues stay. There's nothing to download and no Terminal command.

If macOS won't let Courtside replace itself, Courtside stays on the old version and says so the next time it opens, with a **Show in Finder** button for the new version it downloaded. Quit Courtside, drag that **Courtside** into Applications and click **Replace**; no Terminal needed for that one either. If macOS asks whether Courtside may modify apps, allow it (or turn Courtside on in **System Settings > Privacy & Security > App Management**) and the next update installs by itself.

**On 0.3.1 or older?** Those versions can't update themselves, so get 0.3.2 by hand, one last time:

1. Click **Download now** in the popup (or the version label) and unzip the new zip from Downloads.
2. Quit Courtside with **Cmd + Q**.
3. Drag the new **Courtside** into Applications and click **Replace**.
4. Run the Terminal command from step 3 of the install steps again, then open Courtside. Your leagues stay.

## First run

Got an invite from your league owner? Choose **Join with invite** and paste it. That's all: no league ID or cookies needed.

Then pick your team once (on Overview or the Team tab). Courtside remembers it and opens every page on it from then on.

Setting up your league yourself? Pick **Connect ESPN** and paste your league's URL. If you add your own ESPN cookies, Courtside recognizes your team automatically. Private leagues also need the `espn_s2` and `SWID` cookies from your browser (the app explains where to find them). Or start with **Demo league** to look around.

Your leagues are stored on your computer only: `%APPDATA%\Courtside` on Windows, `~/Library/Application Support/Courtside` on a Mac.

The **Assistant** tab answers questions like "who should I pick up?" using Courtside's own projections and simulations. It has a daily allowance per computer, or you can add your own OpenAI key on that tab.

To bring the rest of your league in, press **Invite** in the top bar and send them the message it copies.

Both downloads were built from this release's source by the "Build desktop app" workflow, which self-tests the projection engine in the build and in a test installation before publishing.
