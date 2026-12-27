# GalNet News player guide

This guide explains what the pages show and how GalNet News works. The [main README](../README.md) includes [screenshots](../README.md#screenshots) and installation instructions.

GalNet News starts with X4. Open [GalNet News](http://localhost:8474/) in your browser. See [Companion startup](#companion-startup) for storage and manual startup.

For development, run `python galnet/server.py` from the repository root on Windows with Python 3.11 or newer. Open [GalNet News](http://localhost:8474/) on a second display on the same PC. Stop a foreground server with Ctrl+C. The app uses the Python standard library and runs locally.

- **Loading** appears for a moment when you open the page. GalNet News rests while nobody reads it, so the first page can take a second or two.
- **No game yet** means that GalNet News has no saved or live game data. Load a save and let the clock run for a few seconds. **Offline** means that the companion stopped before it could answer, for example because X4 closed.
- **Live** shows the ship, sector, active mission, offer count, territory totals and diplomacy matrix. The bridge reports faction sector counts and ownership changes. Named locations and operations can also appear in public X4 news. Mission offers appear as a count, without their descriptions.
- **Stale** marks a snapshot older than ten seconds. Opening another tab or restarting the companion preserves the most recent edition. Loading a save starts fresh live tracking and restores eligible stories from that exact save. A quick X4 interface reload preserves the edition and active engagements when the game process, clock and X4Native log confirm continuity.

The default **Front page** shows up to six stories from the last two hours of game time. Change the range to one, two, four or eight hours. The newsroom applies the faction and time filters to the retained stories before picking headlines. One story has the most room, up to three more follow below it and **Latest** lists recent reports, including those that missed the front page. **You** shows your situation, stories that affect you and your active mission.

GalNet News writes its own reports in third person. Bridge 1.13 reads the optional organization name from X4’s Empire screen with `GetPlayerFactionName(true)`. If the name is blank or the bridge lacks this field, reports refer to an independent operator. The pilot’s personal name is never used as a substitute. Renaming the organization affects new reports and subsequent updates. Imported game bulletins and mission text retain their original wording.

| View | Selection |
| --- | --- |
| Front page | Major and notable reports ranked by impact and freshness. Each topic gets a chance before another takes a second slot. One shortage maximum, at most two of any other type and one report per named incident sector. One report speaks for a war, unless a recent major loss in another sector stands on its own or there is little else to show. |
| Major | Territory and diplomacy changes, station destruction, at least 20 million Cr lost, at least 50 million Cr in targets hit for a battle report, a confirmed L or XL loss, or a severe regional shortage. |
| All reports | Published articles in time order, including older routine notices. Raw observations remain in SQLite. |

The desk can show fewer than six items when there is little variety. Importance is assigned from the recorded facts before any optional rewrite. The ranking constants are in [frontpage.py](frontpage.py).

On **Major**, **All reports** and sector lists, choose a headline below the map to read the full article on the left. On phones, tap a headline to expand the story in place.

With a faction selected, **Front page**, **Major** and **Latest** give priority to fighting in the faction's territory, confirmed attacks on the lead asset by that faction and its own station or capital losses. A faction also qualifies if it destroyed at least five ships and more than half of the ships lost in the fight. For other fights with priced losses, the faction must account for at least 25% of the value destroyed or lose at least 20M Cr. When no loss values are available, a clear two-sided clash or a named victim can qualify. The desk weighs a participant's own losses abroad and gives extra weight to shortages at its own stations in its territory. A contested-sector story ranks high for the faction that holds the sector, its attackers and the two sides of the headline event. It ranks lower for others, such as a third faction that sent defenders. **All reports** keeps minor mentions. Selecting a sector on the map still shows all reports for that sector.

The label above each headline has the color of its story type. Hexagons, bars and the faction bar use faction colors. White marks the open story or sector on the map, green marks you and gold marks the active mission.

- **Faction bar:** each faction's width follows its sector count. Select one to filter every page and the map. On a phone, a menu at the top does the same. The last entry lists every faction, including those without sectors. Search by name or by the three-letter code in station names, then select one to open its profile.
- **Lead story:** select any headline to read it in place and find it on the map. Solid hexagons count destroyed ships and stations. Outlined hexagons count other distinct targets hit. Both use the owner's faction color. Fights with more than 40 targets get one bar per faction instead: the solid part is destroyed, the outlined part was hit and survived. GalNet News reconstructs older charts when recorded events match the report totals. Gray marks indicate missing attribution.
- **Galaxy map:** select a sector to list every report that covers it in the chosen time range. A dot marks a sector with reports. A sector with none shows the closest reports. Select it again or remove its filter to return. Hover over a sector for its owner, plans against it and the number of reports. The map names the sectors that matter most on the open page. **Legend** explains the colors and marks.
- **Sections:** **News**, **Combat**, **Economy**, **My Empire** and **Full map** at the top cover everything. On a phone they are at the bottom. Combat and Economy have a row of pages, and some pages have several views on the right. The time range applies to all of them. The faction and sector that narrow a page appear as filters above it. Select one to remove it, or **Clear all**. After you follow a link to another page, a link such as **Back to Fleets** returns to where you were, with the same filters and scroll position.
- **Lists and details:** every page has a list on the left. Select a row to see its details and its place on the map beside it. On a phone, the details open below the row. When space is short, a list drops its less important columns first. See [Combat, Economy and faction profiles](#combat-economy-and-faction-profiles).
- **Map colors** follow the open page. Loss circles use the selected value or count and the color of the faction with the highest loss on that measure. Trade risk circles follow the list's ranking, in the color of the main attacker. Invasions marks the target in the invading faction’s color. A solid outline means attacking, a dotted one withdrawing and a dashed one preparing. Preparations appear once they have ships in position or enough assigned. Select a faction to see all of its plans. The bridge supplies no fleet routes. All follow the selected time range except Invasions.
- **Relations** shows the worse of the two diplomatic views. Hover over a hexagon to trace both factions and read their individual views. Click or tap to pin the pair, then select it again to release it. Keyboard users can move with the arrow keys, pin with Enter and clear with Escape. Select a faction to label its partners and opponents. The details compare what the two sides lost to each other and list the biggest wars. Incomplete valuations suppress the verdict.
- **Bigger map** gives the map most of the window. Select it again to return.
- **The round i button** beside a title explains how the figures on that page work.
- **Affects you:** green text marks stories in sectors where you have ships or stations, where you are, one jump away, or that involve you. These rank higher on the front page.
- **Related reports:** up to three earlier stories. The same battle comes first, then the same factions in the same sector.
- **Earlier attempts:** from its third attack on a sector, a faction gets one running story. The earlier attempts are listed below the latest one.

**Hide intelligence** under the map hides the Invasions page, the plans on both maps and stories about them. The browser remembers the choice. The plans come from the faction logic, so they reveal things a pilot could not see. Battle stories that use fleet surveys go back to a plain report of the losses.

### Resizing and small windows

Drag the line between two sections to resize them: the list and its details, the lead story and the stories below it, the map and the section under it, **You** and **Latest**, and the details beside the full map. Each line has a short grip in its middle. Double-click a line to return to the automatic size. With the keyboard, tab to a line, move it with the arrow keys and reset it with Enter. The browser remembers the sizes, and keeps separate ones for a wide window, a narrow window and a phone on its side.

GalNet News rearranges itself when space runs out:

- **Wide windows** always fit the page to the window. Each section scrolls on its own.
- **900 pixels or narrower:** one column that scrolls, with the sections in a bar at the bottom.
- **Narrow lists** turn each row into a card with its name, main figure, bar and a short note.
- **A phone on its side** moves the sections back to the top.

### Phones and tablets

Other devices cannot reach GalNet News by default. To allow it:

1. Turn on **Phone and tablet access** for GalNet News under **Settings > Extensions**, then restart X4. For a standalone server, add `--lan`.
2. Windows may ask whether `GalNet.exe` can use your network. The question can open behind the game. Allow private networks. If you turned it down before, change it under **Allow an app through Windows Firewall**.
3. Connect the phone to the same network as the PC and open the address that GalNet News shows under your situation, such as `http://192.168.1.20:8474`. A PC can have several addresses. Those of WSL, Hyper-V or a VPN do not work from a phone.

Anyone on that network can then read your GalNet News pages, so leave it off on networks you share with strangers. The pages have no controls and cannot change the game. GalNet News refuses requests from internet addresses and from websites that point their own name at your PC.

### Full map

Select **Full map** at the top to switch views in the same tab. The first visit opens the sector in focus. Select the section you came from to return to the previous page and filters, or **Read its reports** to see reports for the selected sector. A headline in the side column opens that story in GalNet News, with the sector as a filter. Reopening the map from the same context preserves its position and zoom. Only the active view polls for updates.

The [/map](http://localhost:8474/map) bookmark, browser Back and Forward, and opening links in a separate tab with Ctrl+click still work.

- **WASD** pans the full map. Hold two keys to move diagonally. Panning stops ship following and keeps the selection. Search accepts letters normally. With the map canvas focused, the arrow keys also move the view and **+** and **−** zoom.
- **Zoomed out**, the map keeps highways, wharfs, shipyards, headquarters and your selected ship visible. Green dots mark sectors where you own something. Sectors under attack and those with the most reports show their names. Hover over a sector for its owner, plans and reports. Turn individual layers off in the row above the map.
- **Zoomed in**, one sector at a time shows local traffic and smaller stations. The selected sector takes priority while in view, followed by the sector closest to the center. Scroll or pinch to zoom, drag to move and double-click a sector to fill the view.
- **The side column** lists your property, or describes the selected sector, ship or station. **Follow** keeps a ship in the middle. Search finds sectors, names and ID codes.

The map uses X4's own icons, with the same meaning as in the in-game map legend. Ships turn with their heading. White brackets identify the selection. **Legend** in the toolbar lists the marks for the layers in use.

[icons.py](icons.py) reads the artwork from the X4 installation containing the packaged companion or the game folder in `config.json` for development when the map first opens and keeps it in memory. It belongs to Egosoft, so do not commit it or ship it with GalNet News. If the game folder cannot be read, or the server is older than this feature, the map draws simpler shapes.

[icons.mjs](icons.mjs) picks the icon. The bridge sends the one the game assigns, plus the product group of a factory and whether a station is a faction headquarters. Without that, the map looks up English ship, factory and station names in [iconnames.json](iconnames.json), then falls back to the size and role of a ship or the type of a station. A factory without a known product shows the general factory icon.

Sectors have the same faction colors as the rest of GalNet News, which can differ from those in the game. Contacts use blue for neutral or friendly objects, pink for enemies, red for hostiles, green for your property and pale green for the ship you are aboard. **Faction colors** switches other contacts to owner colors. **Reports** and **Invasions** are optional overlays. The button at the top left of the canvas hides or restores the side panel. The fine hex grid is decorative. GalNet News has sector and object visibility but no cell-by-cell exploration data.

The pilot-seat ID takes priority. As a passenger, you can still see **You are aboard** when GalNet News reports the same sector and exactly one ship within 2 km of your position matches the reported name. The distance allows for movement between readings. Missing or incomplete ship surveys, ambiguous matches and nearby stations with the same name leave the player dot in place. The map checks each update independently.

Live objects need GalNet News 1.13. Its script [galnet_map.xml](../mods/galnet_bridge/md/galnet_map.xml) surveys them. X4 filters contacts through `isinliveview`, including contacts seen by subordinates. The script rechecks visibility before sending each contact. Your ships are listed separately so docked ships stay searchable. Ownership, plans, reports and the fallback player sector come from the existing news feed. The census contains aggregate counts and cannot supply individual coordinates.

**Undiscovered** explicitly reveals the static atlas, even without live data. Otherwise, missing readings hide unconfirmed sectors and gate links. Distances use discovered connections even with this preview on. Both ends of a gate must be known. Superhighways use their direction and the discovery of both sectors. Each sector has its own scale. The main window's **Hide intelligence** preference also controls map plans, stories and counts.

Ship surveys start about every five game seconds and can run longer in busy areas. The script formats up to 30 ships and 24 stations or deployables per 100 ms pass. The page polls every five seconds during normal use and every 30 seconds in the background. Pausing the game stops survey aging. The map hides ship readings older than 15 game seconds and station and discovery readings older than 90. An interrupted feed or a new game session clears tracking. A survey and the page refresh can each contribute to display lag.

### Combat, Economy and faction profiles

| Tab | Page | Shows |
| --- | --- | --- |
| Combat | Wars | Both sides of each conflict, on several measures |
| | Fleets | Combat ships of each faction, and how far shipyard deliveries make up for losses |
| | Territory | Sectors that changed hands and sectors held |
| | Relations | Who is allied with whom, and who is hostile |
| | Invasions, Losses | The pages described below |
| Economy | Wares | What stations are missing, by ware, station or faction. The faction view also shows trade fleets and ships built |
| | Factories | Factory activity and raw material use by faction |
| | Trade balance | Goods sold and bought between factions |
| | Trade risk | The page described below |
| My Empire | | Your property and what threatens it, described below |

**A faction profile** collects everything about one faction. Open it from the list of all factions, the details of any faction, the names under a story, **Faction profile** beside a selected faction or the owner of a sector on the full map. Its four figures open the sections that explain them, and each section links to the full page with that faction selected. The faction bar still filters the news. The bridge reads relations between nine major factions only, so the profile of a smaller faction says which parts are not available.

Profiles include construction reports for the owner even when it has no news channel. Selecting a sector outside the bundled map still opens its reports. Nearby suggestions require known coordinates.

These terms have fixed meanings:

- **Acquired:** ships delivered to a faction by any shipyard.
- **Built:** ships that a faction's own shipyards delivered to anyone.
- **Replaced:** the value of combat ships acquired, divided by the value of combat ships lost. The rate includes the first observation when both records become available inside the selected period. "Up to" means some losses had no price. Missing delivery values or entirely unpriced losses prevent a rate. Ships that X4 creates outside shipyards are not counted, so a faction without shipyard deliveries gets no rate.
- **Capital warships** are combat ships of size L and XL.
- **Sectors taken** count against the last faction that held the sector, even if nobody held it for a while.

The figures have limits:

- Fleet counts are estimates from a survey that takes a few minutes. The page shows when it ran. A survey expires after one game hour, and the page then says when the last one ran. Ships that moved meanwhile can be missed or counted twice. From this version on, the count includes ships docked in carriers and stations. The page says which kind of count it shows and never compares the two. A change since an earlier survey appears only when it is larger than 3% and five ships.
- The Wars page compares territory, stations, capital warships, combat losses and replacements. Incomplete valuations prevent a lead on the affected measure. The bars show what each side destroyed, so more of a color means that this side did better. The faction you follow is on the left, otherwise the side that is ahead on more measures. Map circles show the value destroyed in each sector, by the open war or by all of them, in the color of the side that destroyed more. Replacement bars mark 100% and end at 150%. Profile links open conflicts even outside the first 15. The map and sector filter cover every recorded sector, including those beyond the eight listed in the details.
- Lines show how combat ships and shortages changed during the selected time range. They start at zero. The small ones have no shared scale, so compare the numbers beside them. In a profile, point at the line or use the arrow keys to read a value. A gap means that a reading is missing, for example after a reload.
- The line for combat ships uses only surveys that counted docked ships in every sector. It needs two hours of them, so it does not appear for the one-hour range or with an older bridge. The line for shortages covers all stations that a faction operates and starts when this version of the companion first runs.
- On the Economy pages the faction filter follows the station operator, including stations in another faction's territory. The factory summary always covers all factions. Gaps in shortage charts mean a complete reading was unavailable, often while the first station survey after a reload was still running.
- Shortages use average prices and the quantities that stations are missing. GalNet News does not read buy offers, so check the real price first. Stations of factions that attack you on sight are left out, as far as the last save shows your standings.
- On **Wares**, search by ware, or open **Filters** to narrow the list by operator, sector, value, amount and risk. The number in brackets shows how many shortages each choice would leave. **No riskier than average** keeps places without a rating.
- **Not rated** marks a sector with too few losses on record for a risk rating. It does not mean that the sector is safe.

### Reading an economy

**Economy > Factories** lists factions from most production lines to fewest. Use **Sort** to rank them by the number running, needing inputs, full, paused or in other states. Select **Total lines** to return to the default order.

The top bar covers all production lines. Each faction bar uses the largest faction's line count as its scale, so a faction with half as many lines gets half the length. The colors show running lines, lines waiting for inputs, full output storage, manual pauses and other states. Each production module counts once, including scrap recyclers that alternate between products. The timestamp distinguishes a reading from the loaded save from a complete in-game survey.

Select a faction to see its biggest problem, the input linked to the most waiting lines. Choose another one under **Next in line** to compare. Each bar shows a product's share of those lines. During play GalNet News matches shortages at the station to ingredients used by waiting lines. A line may appear under several inputs, and the survey cannot tell which one stopped it. **Stations short of it** opens **Wares** filtered to that operator and ware. A station may already have a delivery on the way or fall below the value threshold.

**Raw materials** compares Energy Cells per game hour, solid cargo (Ore, Silicon and Ice) and gas (Hydrogen, Helium and Methane). Solids and gases use cubic metres per game hour. Each column has its own scale. Select a column to sort, then a faction for individual quantities in units per hour and Energy Cells produced. Recycling uses Energy Cells and Scrap Metal. Operators such as the Riptide Rakers can use large amounts of energy without consuming ore or gas. Their Scrap Metal use appears separately, in units per game hour. Older surveys did not measure it. The rates exclude mining, trade and individual construction orders, including raw materials used directly by Xenon shipyards.

**Wares** ranks stock gaps at average prices, beside the factory lines that make each ware and the input most of them wait for. Select a ware to see who needs it and who makes it. **By station** lists single stations short of at least 100,000 Cr and leaves out those of factions that attack you.

**Trade balance** estimates the value of sales minus purchases at average ware prices. Factions with the largest combined trade appear first. Bars show the net difference, with deficits to the left and surpluses to the right. Hover over a row for unrounded estimates. Select a faction to see purchases from each partner on the left and sales to them on the right. The figures refresh once per game minute. The page shows the first recorded delivery and the latest update, and flags any known interruptions.

GalNet News multiplies the quantity delivered by the ware's average price from the base game and official expansions. The same calculation applies to earlier recorded deliveries and to orders where no credits changed hands. The figures measure goods moved between factions. Actual payments and profits can differ. The page counts deliveries excluded because the ware has no known average price, for example a ware added by another mod.

Each completed order counts once for the seller and buyer. A hauler buying from one faction and selling to another makes two transactions. Internal transfers, ware exchanges and ship purchases are omitted. **Hide intelligence** hides these balances.

**Latest survey** shows a recent reading. **Period average** uses two complete periods of the selected length and weights each sample by game time. For a two-hour view this needs four hours of comparable history. Skipped sites, changed station counts and gaps interrupt comparisons. A dash means there is no reading. A measured zero means no use at the time of the survey.

**By faction** ranks factions by shortfall, trade fleet or ships built. Map circles show the value of station stock gaps after incoming deliveries. Selecting a sector on the map shows its shortages.

**Hide intelligence** also covers these pages. It replaces fleet sizes with rough figures and hides their lines, fleet positions, production, replacements and planned invasions. **By faction** ranks by shortages while intelligence is hidden and restores your chosen ranking when you show it again.

The calculations are in [strategy.py](strategy.py), the pages in [pages.mjs](pages.mjs) and [industry.mjs](industry.mjs), their lists and details in [table.mjs](table.mjs), the profile in [profile.mjs](profile.mjs) and the lines in [trend.mjs](trend.mjs). They use the histories of the current save, so loading an older save drops what happened after it. The companion only works them out while one of these pages is open. A page asks with `&page=strength`, `wars`, `territory`, `economies`, `supply`, `balance` or `factions` after the channel, or with `&page=profile&faction=` and a faction ID. The snapshot then has a `strategy` part. `fleetTrend` and `shortTrend` in it hold a list of `times` and, for each faction, one value per time or `null`.

### Losses

Select **Combat > Losses** for the destruction ledger. Choose **Value** for estimated credits or **Count** for ships and stations. Bars show the top three sectors, attackers or classes for each faction and combine the rest. Select a faction to see the full breakdown. Hover for exact figures. Select a sector on the map or in the details to narrow the page to it. Select the same sector again to clear it.

**Lost and destroyed** compares losses on the left with confirmed destruction on the right, on the same scale. Factions with kills and no losses appear too. Rows are ordered by combined activity. Missing prices suppress the credit balance. The map and headline totals always describe losses suffered by the selected faction or all factions. Unknown attackers and friendly fire within a faction earn no kills.

The military and civilian counts use the ship's purpose or known model. Unclassified ships appear separately. The costliest ship is the highest known individual ship valuation. **Most contested** selects the named sector with the most recorded losses to identified opponents, breaking ties by credit value. Select its name to inspect that sector.

The ledger includes unreported skirmishes, unpriced assets and unidentified attackers. A missing valuation contributes to the count and makes the displayed credit total a lower bound. The map omits losses with no known location. The first recorded loss is shown when it falls inside the selected interval. Gaps in observation can still occur.

The five highest-value battle, loss and war reports open in **News**. Use **Back to Losses** (or **Back to Trade risk** from that page) to restore the filters, chart and scroll position. Ranking uses the estimated value destroyed in each published report, limited to the selected faction and sector when applicable. A report published during the window can include earlier fighting. When a war report accounts for all the losses of a local dispatch, only the war takes a ranking slot. A separate dispatch about other participants remains available in Reports. The chart counts each ledger entry once independently of the story list.

### Trade risk

Select **Economy > Trade risk** to see where civilian ships are being destroyed. These are ships with a trading, mining, construction or salvage role. Losses of raiding factions such as the Xenon, and losses without a known attacker, are left out. A faction channel filters by the owner of the lost ship. Select a sector on the map to narrow the page to it, and again to clear it.

**By risk** compares sectors by losses per ship present, because a busy sector can lose more ships and still be safer. 1× is the average for all civilian ships in the galaxy. The ship counts come from the 1.11 fleet census. Each survey stands for the time until the next one, up to ten minutes, and only losses within surveyed time count toward a rating. Each sector starts with ten ship-hours at the average rate, so one unlucky loss in an empty sector does not top the list. A rating needs 15 minutes of surveys and two losses in that sector. Ratings always cover all civilian ships, even on a faction channel. They describe recent losses and do not predict an attack. **By losses** ranks by the number of ships lost.

The header shows traffic minutes covered out of the selected period. Loss totals can include earlier events or gaps without fleet readings. Only the sampled intervals contribute to ratings.

**My Empire** shows your property, current location and personal incidents, whichever faction is selected. Sectors that need a look come first. Select one for its hits, losses and trade warnings. Marker area reflects recorded holdings with a minimum size for incident locations. The headline counts your confirmed ship and station losses and their estimated value. Unknown prices make this a lower bound. Other factions' civilian losses have their own line.

| Marker | Evidence |
| --- | --- |
| Red | A player asset took fire within two game minutes. Hits are reported once per sector visit. A confirmed loss replaces the hit. Continuing fire and survival are unknown. |
| Orange | The fleet survey saw combat ships of a faction classed as hostile to you in the same sector. Distances, targets and intentions are unknown. |
| Yellow | The survey saw your civilian ships in a sector where another faction lost civilian shipping within the last game hour. This includes mining, building and salvage. |
| Gray | Property, standings or local fleet readings are missing or outdated. |
| Blue | The selected period contains earlier losses without a higher priority signal. |
| Green | Other holdings or your location. A quiet reading cannot guarantee safe passage. |

The ownership sweep supplies ship and station totals. The operational fleet survey counts roles separately. A difference can reflect timing or eligibility. Until the first ownership sweep, the panel labels fleet counts as provisional. The companion drops sightings after ten game minutes from each sector reading and suppresses current alerts on disconnect. Standings come from the loaded save and later saves, with a caution after 15 game minutes. The panel uses saved relations at or below −25 for general hostility and −20 for military targets. See [threats.py](threats.py).

**Attackers** lists who destroyed the ships. **Cargo** lists what was aboard. The bridge reads the cargo when a ship is first attacked and reports only its most valuable ware, so these figures are minimums. A focused sector also lists the largest open shortages within one jump. Being close to an attack does not prove that it caused the shortage.

Two kinds of **Shipping** story come from the same records, in [raids.py](raids.py):

* **A shift in raids.** A faction destroyed at least three civilian ships in one sector, then none for an hour, and at least three in a sector one or two jumps away where it had destroyed none in the previous two hours. This needs three hours of loss records.
* **A drop in traffic.** At least three civilian ships were destroyed in a sector that usually holds eight or more, and the last three surveys average half the earlier traffic or less, compared with the rest of the galaxy as well. The story reports the order of events and does not claim that the attacks caused the drop.

Each story appears at most once in three hours for a sector.

The calculations are in [risk.py](risk.py). The panel requests them with `&risk=1` after the channel, which adds `risk` and `riskReports` to the snapshot.

A sector is colored by its latest observed owner. Dark sectors are unclaimed. Outlined sectors still await a reading. The bridge surveys all sectors at game start and on each save load, including sectors without activity. Territory totals cover the displayed factions. The feed can reveal information about factions beyond the player's radar.

The map uses names and positions from the unpacked game files. After a game update, run `./tools/Extract-Reference.ps1`, then `python tools/build_galaxy_map.py` to rebuild [galaxy.mjs](galaxy.mjs), and `python tools/build_sector_map.py` to rebuild [atlas.json](atlas.json) for the full map. `python tools/build_icon_names.py` rebuilds [iconnames.json](iconnames.json). Unnamed placeholder sectors are left out.

The logo files are in [design/logo](../design/logo), including `galnet.ico` for Windows. Run `python tools/build_logo.py` to redraw them and [favicon.svg](favicon.svg). The same command generates the [news](galnet-news.svg) and [map](galnet-map.svg) header logos.

### Invasions

Select **Combat > Invasions**. The code is in [invasions.py](invasions.py) and [invasions.mjs](invasions.mjs). Phases need Bridge 1.09. Strength and warship counts need 1.11.

X4 checks launch strength after at least ten minutes of preparation. Staging or construction can still delay the order. The strength threshold and an actual launch have separate labels. The estimated time limit for an assault is ten minutes or one hour for an expedition.

- **Operations** lists attacks first, then plans by strength in position against the minimum. Strength is X4's own score for a force, not a number of ships. Lighter bars show additional assigned strength, which can include reconnaissance. A hit or destruction between the attacker and a known defender in the last two game minutes indicates fighting. A builder sighting alone cannot confirm construction. Double rings show assaults, dashes show preparations and dots show withdrawals.
- **Fronts** groups plans by rivalry, with recorded losses between the two sides in the selected time range.
- **Forces** compares the strength each faction has assigned to attack and to defend against specific invasions. It also shows larger warships outside the faction's own space and its thinnest sector under threat. Ships on patrol or without orders count in neither bar, because the bridge does not separate them.
- **Record** groups all observed launches in the last 24 game hours by attacker and sector. Select a campaign to see attempts, outcomes, control changes and cumulative losses. The span runs from the first launch to the last outcome or the present. Filters include the holder at launch and assigned defenders. A transfer after withdrawal is shown separately and cannot reverse the outcome. Concurrent operations can overlap, so avoid summing across campaigns.

Select a sector for a timeline and a comparison of assigned strength, observed warships by size and recorded losses. Select it again to return to the previous view. Linked reports inside a larger story open automatically. Assigned strength is X4's rating. Local hull counts include visitors from participating factions. Defenders include the holder and assigned allies. Losses cover the sector during the assault and can include third-party action. The attacker's kills can therefore differ from defender losses.

A deadline needs an observed start, so attacks already under way at the first reading show none. X4 can drop a weak plan and start it again between two readings, so a preparation deadline disappears once it passes. The `invasion_log` table records each change of phase and follows loaded saves.

After-action reports use the same launch and loss history as Record, including verified save history. Fleet and force observations expire after ten game minutes. A warning requires a current property reading and a matching preparation reading at the strength threshold within three minutes. It appears at most once in two hours for that faction and sector, and not for a faction that leaves your ships alone and whose last three attacks there ended without a fight. The panel treats standings older than 15 game minutes as unknown.

## How the newsroom works

Keep the companion running to record changes even when the browser is closed. The dashboard checks telemetry every two seconds. Incident reporting runs at the end of each game minute. The bridge cannot reconstruct missed changes. GalNet News can fill in public reports that predate its first observation from the loaded save.

GalNet News waits for the game clock to advance before opening a session with a territory survey. This keeps partial counts from the loading screen out of the news. Direct sector transfers publish at the next minute boundary. The default publication interval for diplomacy and legacy count changes is five game minutes. A pending diplomatic edition may close early alongside a transfer. Pause stops the clock. Use `python galnet/server.py --window 900` for fifteen-minute intervals. A pending window keeps its original deadline across a restart.

Each change enters SQLite before the newsroom writes an article. The newsroom combines repeated changes, suppresses reversals and reports matching two-way diplomatic changes once. Ship, location, offer count and active mission ID changes stay in the local record. Quiet windows produce no filler.

### Sector ownership

When X4 finishes generating the universe, the bridge queues all sectors separately from the ongoing station scan. It reads up to 16 true owners every 100 ms of game time. The native publisher includes the latest readings in `sectorOwners` on subsequent snapshots so the companion can join late. Large maps rotate through smaller groups. Each regular sector visit also refreshes the owner.

The companion merges these readings into SQLite's `sector_owners` for the current run. It ignores unchanged survey readings, keeps unclaimed sectors as `ownerless`, and exposes the result as `owners` on the web page. Survey readings consume no incident sequence numbers and generate no takeover stories. With Bridge 1.07 the companion still learns owners from combat, shortages and transfers.

Bridge 1.03 listens for X4's galaxy-wide sector ownership event. GalNet News groups transfers by sector macro and reports the previous and current owners in one story on both monitored faction channels. A sector that loses its owner is reported as unclaimed or contested. A faction can also control a sector while another contests it. Equal-count swaps still generate reports. The opening survey establishes counts without claiming any takeovers.

Older bridges provide only totals. Those reports flag missing ownership details. GalNet News never identifies a new owner from matching changes in counts or from the faction that destroyed a defence station.

### Live combat and supply reports

The Mission Director feed works with autosaves disabled and `--no-history`. Each game minute the companion groups new observations, checks significance and ranks candidates before writing any article or requesting AI editing. A quiet minute produces no filler. Since 1.05 every qualifying engagement can enter All reports. The front page handles competition for space independently. Sector transfers, station losses, diplomatic changes, capital losses and expensive battles receive the highest starting scores. Freshness, value, player involvement and the player's current sector influence ranking.

| Report | Evidence required in one sector |
| --- | --- |
| Losses | At least 5,000,000 Cr of confirmed destruction, a station or capital ship lost, 20 ships lost, or five confirmed enemy ships destroyed by the player's forces. |
| Battle | Weapon hits between different owners on at least five distinct targets within two minutes. A qualifying loss report covers the same engagement. The value of targets hit measures exposure only and does not raise its importance. |
| Trade warning | At least three trading or mining ships lost within an hour, whatever their value. Losses of raiding factions such as the Xenon do not count. One article follows the sector. |
| War report | One faction lost at least 40,000,000 Cr and five ships to another within two hours, at least three times what it destroyed, in more than one sector. GalNet News can start one new report every five minutes. Further confirmed losses update the same faction pair’s report at the next completed minute, even when the balance reverses. |
| Shortage | An uncovered gap worth at least 1,000,000 Cr across two stations or at one station observed at least a minute apart. A new or spreading gap makes the news from 2,000,000 Cr in one sector or 5,000,000 Cr across several, or at any size if it affects you. The Economy pages show the smaller ones too. Regional changes and recoveries are evaluated separately. |

An engagement starts with an observed hit or loss. Ordinary reports wait for **five game minutes of quiet** or **30 game minutes of continued activity**. A station, a confirmed L or XL ship, an individual loss worth at least 20M Cr or another 50M Cr in cumulative losses triggers an early report at the next game minute. In a named sector, **20 ships lost** or **five enemy ships destroyed by your forces** also trigger a major report, even without prices. Further alerts require another 20 ships, another five player kills or a separate escalation. Hits alone never count as kills.

After five quiet minutes, the most recent qualifying fight can reopen for **30 more game minutes**. The next hit or loss in that sector must match an opposing pair from the last wave, in either direction. Unidentified opponents and unrelated encounters start a separate fight. A reopening updates the same story, retaining the original half-hour schedule and distinguishing the latest wave from cumulative losses. Alerts and the final tally replace the same article. A named attacker comes from the destruction event for that asset. Reports distinguish value exposed to fire from value lost. Stock quantities and credit estimates round down to a multiple of five at the third significant digit. For example, 178,050 units displays as 175,000 and 9,232,517 credits displays as 9.2M Cr. Values below 100 and counts of ships, stations and sectors stay exact. Hover over a credit estimate in the list or beside the chart to see the underlying figures. Valuation, ranking and history use the original measurements.

When the companion observes a save it records the last completed minute's combat state and the remaining hits and losses through the save time. The exact file can restore unfinished fights and their remaining reopening windows on a new load. A later update belongs to the new playthrough. Older saves without this data cannot reconstruct unrecorded engagements.

Each fight report leads with its strongest supported angle, such as a lost station or flagship, a lopsided price, a sudden blow or a long siege. It then gives the losses, how the fight went and where it stands. Ordinary reports stay within 80 words and campaigns within 120. **Figures and evidence** below the story holds pauses, targets hit, crews, valuation notes and links to other fights. "Breaking" and "Developing" disappear 10 game minutes after the event in the headline. The bridge records the attacking faction, so no report credits kills to one ship. Headlines count confirmed losses. Observed targets cannot establish the size of an entire fleet. Every count is a minimum, because the bridge reports the first hit on each ship per survey. If at least three of the same ships fought in another sector within the hour, the reports are linked. The front page then shows only the latest, unless the earlier one is about a different pair of opponents or ranks higher.

Large battles are told from the fleet surveys as well ([saga.py](saga.py)). A battle qualifies after 30 game minutes with 20 ships lost, a station counting as five, if two sides did most of the fighting and one of them arrived with at least ten warships. The story covers the waves, the lulls and the turning points, up to 180 words, with a timeline of up to 11 rows. Surveys are minutes apart, so arrival times are when a fleet was first seen. A battle without recent surveys, or whose loss log does not match the published totals, keeps its ordinary report. Surveys and text are read when the page is built. The saved report never changes.

A war report compares both sides across the two game hours ending at the latest update. It leads with the most telling loss or balance and lists losses by sector under **Figures and evidence**. Its chart and combined value count each confirmed loss once, using the two factions named in the destruction record. Open the battle reports below the chart for local details. A dispatch folds into the report only when its losses match the ledger. Fights involving other factions stay separate. The broader War footing panel also includes other opponents.

The war record keeps confirmed losses for 24 game hours. GalNet News saves the ledger with the save fingerprint, including an empty ledger. Losses without an identified attacker appear on the map but not in a war footing.

### Plans, relations and activity

These reports need Bridge 1.09. The reasons for defences and withdrawals need 1.10.

| Report | Evidence |
| --- | --- |
| Intelligence | An invasion that leads somewhere: five ships or a station lost, at least 15 attackers and ten defenders in the same fleet survey, a construction ship of the attacker seen in the sector during the attack, a foothold or a takeover. Attacks near your property also count, until three in a row end without a fight. Every attack on your own sector is news. One article follows each invasion. The others are only in **Combat > Invasions > Record**, because X4 orders attacks constantly and most time out after ten minutes. Rules are in [outlook.py](outlook.py). Plans already in place when a save loads are not reported as new. |
| Contested sector | A sector changes hands or is invaded, and at least one more event bears on who controls it. See below. |
| Diplomacy (drift) | Standing between two monitored factions moves by at least five points within two hours, on the -30 to 30 scale. |
| Capture | A station, L or XL ship, a ship worth at least 5,000,000 Cr or any player ship changes owner. The page calls it an ownership transfer, because a sale or a gift looks the same. |
| Construction | A new station starts operating, or a shipyard completes a carrier, destroyer or battleship. Launches are grouped by hour. |

### Contested sectors

One article follows the struggle for a sector. It highlights changes of control, repeated withdrawals, station losses and sudden bursts of fighting. The ownership bar appears when control changes. Individual reports open underneath.

The ship table counts confirmed losses between the factions involved during the period above the headline. Fights involving other factions can have separate reports. Bar length compares the number of ships lost. Values cover ships only. Ships with an unknown role appear separately, and a ≥ sign marks a lower bound when some ships have no price. Open **Which ships were lost?** for the models.

Expand the assaults for the orders and outcomes in this report. A longer campaign may include earlier attempts outside the displayed period. Where available, the survey shows warships present shortly before the order, the highest observed count for the attacking faction and the latest reading during the attack. Ships can enter and leave between readings. These counts cannot tell us how many ships took part or survived.

The story stays open while the sector is unclaimed or under attack. Otherwise an hour without a new event ends it, and the next event starts a new story.

**"In response to" always comes from the game.** X4's faction logic records which invasion a defence force is assigned to, and orders defence platforms in a sector only while an invasion targets it. The bridge reads both every 30 seconds. Without such a record the article gives only the order of events. A defence already in place at the first reading has no start time. X4 deletes finished plans, so reasons cannot be recovered for events from before Bridge 1.10. It picks invasion targets partly at random, so there is no motive to report for the choice of sector.

With intelligence hidden, the same article is written from public events only. If those do not make a story, the individual reports return.

Ship roles, sizes and types, ware uses and average prices, and sector connections come from [gamedata.json](gamedata.json). After a game update, rebuild it with `python tools/build_newsroom_data.py`.

### Economic reporting

1.06 aggregates one current reading per station and ware across five game minutes. Bridge 1.07 groups sectors by their true owner and treats unclaimed sectors separately. With 1.04 data, the fallback groups operators, including Pioneers with Terran and Ministry with Teladi operations. Reports name the actual station operators. The fallback does not establish sector control.

During the first three minutes after detection, new observations refine the starting estimate. Comparisons wait five minutes after a baseline. Spreading requires more sectors and stations and at least 15% greater uncovered value. Worsening requires at least 25% and 5M Cr growth. A major regional crisis requires at least four affected stations across three sectors, 50M Cr uncovered and at least 75% of target inventory still missing. GalNet News selects one economic story per minute at most. New deficits have a five-minute cooldown. Updates within 30 minutes reuse the article. A recovery requires explicit evidence at every affected site. Stale or missing observations alone cannot establish recovery.

Bridge 1.07 sends a final stock check with `flagged=false` after X4 clears a shortage warning. Increases in stock or orders that cover the gap can also resolve a shortage. The bridge adds `stationName`, `sectorOwner` and the ship size class `shipClass` where applicable. The companion remains compatible with older bridges.

Bridge 1.04 calculates `uncovered = max(0, target - current - incoming)` for each station and ware flagged by X4. Incoming units are ordinary, nonvirtual trade reservations to sell to the station. A reservation can be cancelled and does not establish an arrival time. The value used for selection and importance is the uncovered amount multiplied by X4's average unit price. Each station contributes its latest reading once. A fully covered reading ends that station's shortage streak. Surplus orders at one station cannot cover another station. Existing articles describe conditions at publication.

The SQLite `events.after_value` JSON for `kind='shortage'` includes `target`, `current`, `incoming`, `uncovered` in units, `unitPrice` in Cr and `credits` for the remaining gap. Covered readings remain available under the usual retention limits. Repeated identical readings within 30 game seconds are skipped. Later repeats refresh `stock_latest` and are compacted at the minute boundary. Regional samples in `economic_history` preserve the stock totals for each region and ware. The original article's `facts` retain the three stock totals, uncovered units and estimated credits for the affected stations. These totals also go to the optional AI editor.

New shortage reports keep the readings behind the eight largest gaps in `facts.stationReadings`. When more sites contribute, `facts.remainingStations` holds their combined figures. These snapshots use the same observations as the regional totals and stay with the report after the raw events expire. Use the exact unit counts for comparisons. Displayed values are rounded independently.

Bridges 1.02 and 1.03 report sector names even for undiscovered sectors and value shortfalls before incoming deliveries. Older records have no delivery breakdown. Bridge 1.01 supplies no prices, so an unpriced shortage needs four stations. Its ambiguous “Unknown Sector” readings cannot establish a local battle or shortage. Confirmed losses there are grouped separately and require a single qualifying asset.

X4 supplies the object's current value including units and upgrades. GalNet News divides it by `1Cr` and uses whole credits. It uses the highest value observed during the attack for the same object code, type and owner, because X4 lowers the value with every module, turret or engine lost. Hits more than five minutes apart count as separate attacks. Without an earlier hit, it uses the value at destruction. Losses saved by older versions are corrected when their hits are still on record. This estimates destroyed assets. Actual rebuild costs may differ. Unpriced assets contribute no credits and are identified in the report. The ship and player thresholds apply independently of price. To change the credit minimum, start the companion with e.g. `python galnet/server.py --loss-credits 10000000`.

Each 100 ms survey step discovers ships and stations in one sector or checks up to two stations. The script reads production, workforce and building insufficiencies plus production shortages below 10% of target stock. It forwards one attack per target per survey pass and tracks destruction separately. Both name the true owner of each ship, even under cover. It excludes drones, deployables, despawns, scrapping and losses triggered by a destroyed parent. Collisions and self-destruction can count toward asset losses. A hit alone never counts as a loss. Sector grouping can combine separate skirmishes in the same area.

Coverage builds over the first scan. Short-lived objects may disappear before discovery. The bridge repeats up to 160 observations from the last 60 game seconds, subject to the shared memory limit. The companion records sequence numbers to skip replays and shows the number of missed observations beside the active mission. Old bridges still supply the other panels while the incident feed waits.

### Saved editions and public news

The companion finds the save behind each session by its game time. It looks for the file saved just before the first frame, using the session times in the logs of X4Native and the bridge. No launch options are needed. With `-debug all -logfile debuglog.txt`, X4 also names the loaded file, and GalNet News uses that first. If GalNet News joins more than two minutes after the loading screen, or the save has been overwritten, it does not guess: the session starts without earlier history. Its own saves count from then on, as they do in a new game. If several X4 profiles exist, GalNet News uses the one where the bridge ran last. Pass `--profile PATH` with the folder containing `save` to choose another.

Keep the companion running while saving. It checks for new saves about every five seconds, and once more when X4 closes or another save loads. A file that cannot be read is tried three times and then skipped. For each completed save it observes in the current campaign, GalNet News stores a SHA-256 fingerprint of the file, links to retained articles published by that game time and the text of the reports that can still change. On load, an exact match restores those stories with their original times, filters and shortage cooldowns. It also restores the open needs of stations, with the age of each reading, until the bridge visits those stations again. The same filename or campaign alone cannot restore stories. Events after the save, live incident counters, old opening surveys and shortages without incoming delivery data stay out. A report updated past the save point returns with the text it had when the game was saved. Saves from before this text was kept rebuild their battle reports from the saved fights; other updated reports return with the next event. An unrecognized save starts with a fresh survey and any public X4 news available.

A background reader opens the matching XML or compressed XML save read-only. It imports only logbook entries categorized as news and messages from Galaxy Network, with their original game times. It skips other mail, tips, mission updates and ordinary trades, and any logbook above 16 MB. Later public reports become available after a save or autosave in the same campaign. Original game reports are labeled in the reader and excluded from AI requests. Use `--no-history` to stop reading saves. Already imported reports remain until they age out.

#### Empty war ledgers after a reload

An empty snapshot records zero losses. If an older save has no snapshot, GalNet News uses the recorded cutoff for each parent run when available. A quiet intermediate run still marks a branch point. Saves from before 1.11 may only have inferred boundaries. Already saved incorrect totals cannot always be identified retrospectively.

To reproduce with test saves in one campaign, let GalNet News observe each save before continuing.

1. Write `save_010` with a GalNet News article and zero recorded losses.
2. Record a loss and quicksave. Record another loss and write `save_009`.
3. Reload `save_010`. Advance past both loss times without recording any hits, losses or shortages. Overwrite the quicksave and `save_009` on this new timeline.
4. Reload each replacement save. Both should show zero losses. Record a new loss, restart the companion and verify only that loss remains.

### Collection in Bridge 1.11 and 1.12

The companion records these measurements independently of the news panels. With [debug logging](#debug-logging) on, hover over **Live** for the last fleet survey, launch count and collection gaps. The local snapshot includes a `collection` summary. Incomplete sweeps are discarded on a gap or a reload. Wait for the next full sweep after restarting the companion.

* **Fleet census.** The existing sector survey classifies up to 48 ships per pass by true owner, size and primary purpose. It counts operational S/M/L/XL ships and excludes drones, deployables and mass traffic. Each sector has its own sampling time. A moving ship can be counted twice or missed between sectors. Empty sectors count toward survey completeness.
* **Invasion sectors.** The companion uses a complete local count as soon as it arrives during an assault, even before the galaxy sweep ends. Bridge 1.12 queues a ship-only scan when it first sees an assault. Repeated observations of the same assault do not queue another scan. The queue shares the regular 48-ship work limit and yields to normal work between targets. The scan follows detection by the faction survey, which rests for 30 seconds between rounds.
* **Timing.** The faction survey can report the new phase before the next game snapshot. GalNet News accepts a matching force reading or a dedicated priority count up to five game seconds early. Ordinary ship counts must be at or after the observed launch. Priority scans update Invasions only. Traffic ratings and galaxy totals still use the full census.
* **Production.** Each observed S/M/L/XL shipyard completion records the ship ID, model, size, recipient faction, shipyard faction, sector and value. Count the ship once in `ship_launch`. L/XL launches still use the news queue as well. Ships created outside shipyards are outside coverage.
* **Invasion forces.** The survey records directly assigned lead ships in `ships`. Escorts can add strength without increasing that count. Cached strength can also include requested ships. Recon contributes to assigned strength. Only performing staging and defence groups contribute to ready strength. The survey also reads desired strength and the minimum launch threshold. Missing scores remain null. Defence groups identify their invader.

The news channel announces a sequence number for a separate 2 MiB shared memory ring, `Local\X4Mods.GalNet.Collection.v1`. Each of its 2,048 slots carries a revision, byte length, game time, sequence and session followed by a UTF-8 record. Monitor `collection.missed` and `collection.invalid` separately from `missedIncidents`.

Use `collection.history(db, run, kind, start, end)` with a newsroom connection and game times in seconds to read retained samples. The kinds are `fleet`, `forces` and `ship_launch`. The first two use compressed JSON in `collection_history`. A new sample replaces the previous one in the same bucket. Exact saves observed with 1.11 carry the time cutoff for each parent run, even if it recorded no activity. A bucket updated past the cutoff is omitted on reload.

### Retention

The local database defaults to `galnet/data/galnet.sqlite3`. Use `--db PATH` to choose another file. It holds one restart checkpoint, including the last saved snapshot and active mission text. An unchanged clock tick causes no database write. The database is outside the HTTP file list and ignored by Git.

Records never expire by real time, so a save still has its history after a long break. The oldest rows go when a table is full.

| Data | Maximum age | Maximum rows across all sessions |
| --- | ---: | ---: |
| Combat and other non-stock observations | 7 game days per run | 100,000 |
| Raw stock changes | 30 game minutes per run | 40,000 |
| Five-minute regional snapshots | 24 game hours per run | 150,000 shared with hourly |
| Hourly regional snapshots | 7 game days per run | 150,000 shared with five-minute |
| Shortages by station operator every five minutes in `operator_history` | 24 game hours per run | 6,000 |
| Completed invasion sector counts in `invasion_survey` | 24 game hours per run | 4,096 |
| Fleet census, invasion forces, resource surveys and the latest factory snapshot per run | 24 game hours per run | 6,000 combined |
| Ship launches | 7 game days per run | 150,000 |
| Inter-faction ware deliveries in `trade_sale` and interruptions in `trade_gap` | 24 game hours per run | 150,000 deliveries and 6,000 interruptions |
| Articles with original text, facts and optional rewrite. The active session's last eight game hours are kept first, then the reports of the 50 latest saves | None | 4,096 |
| Saved editions containing links to retained articles, with the state of fights, wars and shortage topics | None | 500 |
| Open station needs of a save | None | 100 saves |
| Combat tracking | Active until five quiet minutes, then eligible for reopening for up to 30 more minutes | One active or recently closed fight per sector in the current session |

Pruning runs at startup and hourly. Game-time windows advance with the simulation. Economic count limits are checked every five game minutes and during regular pruning. SQLite reuses freed pages and gradually reclaims space. These are limits on records, not a fixed file size.

## Optional AI editor

**AI editing is off by default.** GalNet News writes reports locally and needs no account. If you opt in, Claude Code or Codex CLI can research and rewrite the lead article and up to five other eligible stories on the default front page. Other reports keep their original wording. You can always choose **Read original** on an edited article.

### Before you turn it on

The selected command-line app sends game evidence to its provider under your account. This can include names you chose, faction intelligence, prior coverage and game history. The editor can use four read-only tools to look up losses, trace a timeline, inspect surveys and query selected data from the active save's live GalNet history. **Hide intelligence** controls what you see on the page. It does not turn off this research.

GalNet requests one story at a time per worker, with up to two workers. Requests can continue in the background while you play, even with the browser closed. Your provider's usage limits or charges apply. GalNet has no daily spending limit. If you want to keep all game data on this PC, leave the editor off or use a local model with Ollama.

### Connect Claude Code or Codex CLI

1. Start X4 with GalNet News once, then exit X4. This creates the settings folder.
2. Install **one** of the command-line apps for the Windows account that runs X4. Follow the provider's Windows instructions, then open PowerShell and sign in. GalNet launches the Windows executable directly. A desktop chat or an installation only inside WSL is insufficient.

   | Editor | Install | Check | Sign in |
   | --- | --- | --- | --- |
   | Claude Code | [Anthropic's quickstart](https://code.claude.com/docs/en/quickstart) | `claude --version` | `claude auth login` |
   | Codex CLI | [OpenAI's setup guide](https://developers.openai.com/codex/cli/) | `codex --version` | `codex login` |

   Claude Code requires access to **Opus 5.6** and uses low effort. GalNet checks the model version and reads the structured headline and article from Claude Code. Codex uses the CLI's default model with low reasoning effort. GalNet does not need your API keys or a separate MCP installation.

3. Run **one** of the following PowerShell commands with X4 closed. Each replaces the editor choice for your Windows account.

   **Claude Code**

   ```powershell
   Set-Content -LiteralPath "$env:LOCALAPPDATA\GalNet\editor.txt" -Value 'claude' -Encoding ascii
   ```

   **Codex CLI**

   ```powershell
   Set-Content -LiteralPath "$env:LOCALAPPDATA\GalNet\editor.txt" -Value 'codex' -Encoding ascii
   ```

4. Start X4 and load a save. Open [GalNet News](http://localhost:8474/) and select **News → Front page**, **All** and **2h**. Look for the editor name and **Read original**.

New stories appear in their original wording while the editor works. When figures change, GalNet keeps the last edit with its matching time and figures for up to ten game minutes. Major changes qualify for a new request immediately. Smaller changes qualify five game minutes after the previous request if the story is still on the default front page. A change in sector control or battle outcome removes the old article at once. A successful edit needs no new request while the story stays unchanged.

### Turn it off

With X4 closed, delete `editor.txt` or run this command, then start X4 again.

```powershell
Set-Content -LiteralPath "$env:LOCALAPPDATA\GalNet\editor.txt" -Value 'off' -Encoding ascii
```

This setting persists across mod updates. Source users can pass `--editor off`, `--editor claude` or `--editor codex` for a single session. If you use `--db`, place `editor.txt` beside that database.

### If articles stay in their original wording

- Open `%LOCALAPPDATA%\GalNet\companion.log`. The startup line shows `procedural`, `Claude Code · Opus 5.6 · Low` or `Codex CLI`. Look for `Editor scheduled`, `Research story=` and `Editor accepted`. A quiet save may have no new eligible stories.
- Check `reason=` on an `Editor rejected` or `Editor unavailable` line. For example, `missing_structured_output` means Claude Code returned no structured article, `empty_body` means the article was blank, and `unexpected_model` means GalNet could not confirm Opus 5.6. These messages omit the draft and your account details.
- Check that the file is named `editor.txt`, including the extension, and contains only the chosen name. Check your sign-in and update the CLI if it does not recognize an option. Check that you have access to the requested model and have usage left.
- If the executable is missing or you have multiple versions, set the Windows **user environment variable** `GALNET_CLAUDE_EXE` or `GALNET_CODEX_EXE` to the full path of your installed `claude.exe` or `codex.exe`. Use the executable itself, without quotes or extra arguments. Restart Steam and X4 so they inherit the new setting.
- Choose only one editor. Clear `GALNET_OLLAMA_MODEL` and omit `--model` before enabling a CLI. When both are configured, GalNet uses procedural news.
- If a request fails or the article cannot be read, GalNet keeps the original. It tries the same revision at most three times per session. Repeated provider failures pause new requests for progressively longer intervals, from one to 30 minutes. A successful edit resets the delay. The editor can still make factual mistakes. Compare the original and **Figures and evidence** when a claim surprises you.

### Use Ollama instead

The separate [Ollama](https://ollama.com/) option rewords new articles using a single worker. It receives the original report, notes and supporting evidence. The front-page research tools are specific to the two CLI options above. To use Ollama, leave `editor.txt` set to `off`, download a local model, and set `GALNET_OLLAMA_MODEL` to its exact name before launching the companion. Clear that variable to stop using Ollama. Source users can also run the following command.

```powershell
python galnet/server.py --model YOUR_LOCAL_MODEL_NAME
```

The companion connects to Ollama at `127.0.0.1:11434/api/chat`. Choosing a cloud model there sends report data off your PC.

For a standalone test with a separate database, combine `--db PATH` with `--no-live` to skip both live feeds and save imports. Using `--no-history` alone only skips the save imports.

## Companion startup

X4Native loads `native/galnet_bridge.dll`. Once the bridge subscribes to game events it looks for `companion/GalNet.exe` relative to its own DLL. A missing bundle leaves the publisher available for a standalone server. The bridge does no launch work on the frame loop. The companion runs out of process at a lower CPU priority than the game, without opening a browser or console.

- The child holds a Windows instance reservation for the port from process creation through exit. It checks a wait-only handle to the X4 process every server poll, including when the game is paused. Exiting X4 closes the managed companion. A UI reload, a return to the title screen or a save change leaves it running. If the companion exits early, another bridge load can start it again.
- If the port is already occupied, the bridge skips launch and leaves the existing process alone. To opt out, put an empty `manual-only.txt` beside `GalNet.exe`. `Deploy-Mod.ps1` keeps this file when it updates the mod, and stops without changing anything if `GalNet.exe` is still running. For a nondefault port set `GALNET_PORT` before starting X4. Keep one server per database.
- The bundled app stores its database and rotating log in `%LOCALAPPDATA%\GalNet`. The developer server still defaults to `galnet/data/galnet.sqlite3`. Histories stay separate. To carry one over, stop both servers and copy a consistent SQLite backup to the new location before first use. To keep using the existing server instead, start it before X4.
- The source build uses the Python standard library. The companion build installs PyInstaller in a private environment under `build/`. Only the app code, web assets, generated lookup data and Python runtime belong in the companion folder. Keep the entire `_internal` directory next to the EXE.

## Using a live game

This version is for X4 9.00 build 634655. It needs X4Native for the same build and Protected UI Mode off. Players install the [release files](../README.md#install). To install your own build, set the game folder in `config.json`, close X4 and run the following from the repository root in PowerShell 7. The first command also installs X4Native.

```powershell
./tools/Build-Native.ps1 -InstallX4Native
./tools/Build-GalNetCompanion.ps1
./tools/Extract-Reference.ps1
./tools/Deploy-Mod.ps1 galnet_bridge
```

GalNet News 1.13 and later include the map. If the older **GalNet Map Bridge** is installed, delete `extensions/galnet_map` from the game folder. With both installed, two copies would write to the same map channel.

Enable GalNet News and X4Native, restart X4, then load a save. Check the ship, sector, active mission, sector counts and diplomatic relationships against the game. Reload the exact save and check that pre-save reports return and post-save developments disappear. The bridge has no controls for sending commands to X4.

## Debug logging

Debug logging is off by default. Turn on **Debug logging** for GalNet News under **Settings > Extensions**. The bridge follows the setting at once. The bundled companion follows it the next time it starts, so restart X4 to include it. For a standalone server, add `--debug`.

| | Off | On |
| --- | --- | --- |
| Bridge | No timing | Times its callbacks, adds `performance` to the snapshot and writes two summary lines a minute to `galnet_bridge.log` |
| Companion | Logs startup, shutdown and errors | Also writes the time spent on each stage and response once a minute to `companion.log` |

Startup messages, errors and the survey durations that the map needs are always present. X4Native writes its log on the game's own thread and waits for the disk after each information, warning or error line. That can take 25 to 45 ms per line. Use `x4n::log::debug` for anything written during play.

## Performance

### Bridge

With debug logging on, hover over **Live** to inspect the bridge's work during the latest 60 one-second buckets of real time. The same figures are available as `performance` in [the local snapshot](http://localhost:8474/snapshot). The first minute fills gradually. Session counters reset at game load. An older build can omit the timing block. When the 64 KiB channel is full, the bridge leaves out the oldest incidents that do not fit.

The frame cost adds up the native observation handlers since the preceding UI tick and the current tick's work. The summary covers completed ticks, so a publication's own cost appears on the next snapshot. The two counters use strict thresholds of 0.5 ms and 1 ms. A frame above 1 ms counts toward both. These are monitoring targets and do not throttle collection. The 99th percentile is an upper bound from a fixed histogram.

The per-call breakdown separates idle checks, faction reads, snapshot assembly and publication, incident handling, ownership and property surveys, faction plans, defences and relationship observations, and the map. Times measure elapsed work inside the native bridge. They exclude the Mission Director scans before a message reaches the bridge, X4 physics, rendering, and the external companion. These measurements cannot establish the game's frame rate or total mod overhead. The bridge retains bounded counters in memory and writes no per-frame history.

The bridge normally checks sector counts and relations every ten seconds, one faction per UI frame. Checks continue for the first minute after loading, even when paused, because X4 may still be counting sectors. After that, paused snapshots reuse the last complete set. The bridge checks all factions again when play resumes or a sector changes hands.

### Measuring industry surveys

The station survey checks up to 24 production modules per 100 ms game step. When X4 reports overflowing output, idle lines making that product count as full. The overflow report covers the whole station, so an idle sibling making the same product can share the label. Running lines, input waits and pauses keep their own states.

Resources uses the same galaxy-wide station visits as Factories, including stations outside the player's map. Rate queries run for at most one station per UI frame, at least 20 ms apart in real time. A successful survey starts a four-game-minute interval before another can start. A pause suspends collection. Five game minutes without progress or a missing station message invalidates an incomplete survey. Turn off **Survey industrial resource use** to stop the rate queries. Factory states and shortages continue.

In debug logs, `resourceSurvey.lastSites` and `gameSeconds` describe the last completed survey. During a survey, compare `received`, `counted`, `pending` and `skipped`. For a rejected survey, check `lastFailure` and the separate counters for invalid sites, station code mismatches, changes of operator and invalid rates.

1. With debug logging on, load the same save at the same location and keep camera, simulation speed and open panels the same. Run for at least two full sweeps. Keep a copy of each `galnet_bridge.log` before restarting.
2. Compare the previous build, this build with resource use off, and this build with it on. Repeat under SETA. Check that `collection.factoryTime` and, when enabled, `collection.resourceTime` advance in the snapshot. Check for missed or invalid rows. Compare a factory with the station overview in X4.
3. Run `python tools/measure_industry.py before.log off.log on.log`. Compare native mean per frame, the highest p99 upper bound and peaks for resource polling and factory forwarding. The factory duration is elapsed game time for a sweep. Forwarding excludes the script work that collects the data. Compare frame times in X4 as well, especially around large complexes. Use separate runs to avoid mixing settings in one minute.
4. The offline native test `bridge_test.exe --bench-resources` measures scheduling and message handling with simulated game calls. It cannot tell you how long the engine spends answering a query.

### Companion

The companion always records. It stops rebuilding the front page and panels 20 seconds after the last page request. The next request waits up to two seconds for current pages. If the rebuild takes longer, the news endpoint returns `null` and the map keeps live positions without a news overlay until a later poll. A hidden browser tab asks for news and map data every 30 seconds.

## Data and checks

The UI reads `GET /snapshot?hours=2&view=front&channel=` every two seconds, or every 30 seconds in a hidden tab. Use 1, 2, 4 or 8 hours, a view of `front`, `major` or `all` and a faction ID or an empty channel. The default `GET /snapshot` returns the two-hour front page. The response is JSON or `null`. Schema 1 includes a session identifier, publication time in Unix milliseconds, game time in seconds, ship and sector names, an offer count, an optional active mission, and faction rows. Rows contain a faction ID, sector count and directional relations (A ally, W hostile, E enemy, N neutral). Since 1.08 the server adds `owners` (latest faction ID by sector name), `places` (reports in the time range by location) and, for the front page, `wire`. Loss reports add `facts.lossesByOwner` with ships and stations by faction. Since 1.09 it also adds `war` (losses between each pair of factions and by sector in the time range), `plans`, `scores` and `assets`, and items can have a `stake` and a `thread`. Since 1.10 a `Contest` item has the reports it covers in `dispatches` and a version without intelligence in `facts.public`. The bridge adds `reason` to invasion plans and sends `defences`, each with a faction, sector, the invaders it is `against` and either a number of `ships` or a station `code`. A different transport can provide the same format.

The X4Native extension samples one diplomacy row per UI frame after game load, then publishes about every two seconds. Local Windows clients read the 64 KiB mapping `Local\X4Mods.GalNet.v1`. Two little-endian 32-bit words precede the UTF-8 JSON, a revision and payload length. Read only matching even, nonzero revisions before and after copying. The writer never waits for the reader. The web server binds only to the loopback interface unless [phone access](#phones-and-tablets) is on.

The full map reads `GET /map/frame`, with `?hours=` for the selected range. When X4 is closed it keeps the last sectors, owners and reports of the same save, marked **Stale**. It pairs the last complete map sections with a projection of the companion's in-memory news edition. During a load, or when live map data is present and the news is stale, predates the map load, comes from another process or runs ahead of the map clock, the companion withholds that overlay. The bridge writes map data to a separate 1 MiB mapping, `Local\X4Mods.GalNet.Map.v1`, described in [map.h](../native/galnet/map.h). Either feed keeps working if the other cannot open its channel. [livemap.py](livemap.py) also exposes `GET /map/live` for diagnostics, returning `null` after ten seconds without a heartbeat. Ship positions and map telemetry stay out of SQLite.

Turn on [debug logging](#debug-logging), then run `python tools/measure_map.py` to inspect callback times, batch sizes, survey durations and UI frame gaps around contact scans. The native timer covers callbacks only. Frame gaps include other game work. Tab throttling affects the page only.

For an optional comparison build, keep debug logging on and set the **Restart** cue's `$Samples` to 90 in [galnet_map.xml](../mods/galnet_bridge/md/galnet_map.xml) before validation and deployment. The default is zero. After 20 game seconds the experiment interleaves 30 trials each of a control, the normal visibility query and the same query without the visibility filter. It discards the resulting lists and sends only counts. Check the tool again after about two minutes of normal, unpaused play. Each sample uses the longest of three adjacent UI intervals to allow for event delivery delay. Compare the median and 95th percentile across repeated runs from the same save. This detects possible stutter, not isolated query execution time. The unfiltered result excludes the additional work of obtaining visibility, formatting and sending every ship. Restore zero for normal play.

After building, use the following checks. CMake ships with the Visual Studio C++ tools. Node.js 22+ runs the feed tests.

```powershell
$cmake = ((Get-Content build/galnet/CMakeCache.txt | Select-String '^CMAKE_COMMAND:INTERNAL=').Line -split '=',2)[1]
& $cmake --build build/galnet --config Release --target bridge_test launcher_test
& ./build/galnet/Release/bridge_test.exe --bench-diplomacy
python tools/test_galnet_launcher.py
python -m unittest discover -s galnet
node --test galnet/atlas.test.mjs galnet/feed.test.mjs galnet/risk.test.mjs galnet/invasions.test.mjs galnet/pages.test.mjs galnet/icons.test.mjs galnet/split.test.mjs
```

The diplomacy check simulates a paused load with nine factions. Expect 54 faction reads during the first minute, zero extra reads during a later five-minute pause and nine on resume. To measure actual costs in X4, let the first minute pass, then compare the `diplomacy` count and peak in the debug log for a full minute paused and a full minute of play.

To check combat headlines beyond the fixed story samples, run `python tools/replay_galnet_fights.py path/to/galnet.sqlite3` from the repository root. The command reads the archive in read-only mode. It replays each session in memory twice, once uninterrupted and once with a save and reload near the midpoint. It compares publication times, wording and loss totals and checks for headline changes without new losses.

It also restores each retained combat snapshot independently, finishes the partial minute and lets the fight go quiet without drawing events from a later timeline. Where a prior lead and unchanged toll are available, it checks that the same event still leads. Older wording is refreshed before comparison when the supporting evidence survives. A mismatch fails the run. Use `--jsonl` to inspect uninterrupted versions and `--organization` to set the player name. Missing events and the actual timing of X4 callbacks cannot be reconstructed.

GalNet News refreshes older procedural reports for display using the evidence available at publication on that save's timeline. It keeps the saved articles and their timestamps intact. Imported stories, editor rewrites and reports without enough supporting evidence keep their earlier copy.

The launcher tests need the staged bundle and native test host. They use disposable copies on separate ports, load the actual DLL, check that the same child survives repeated unloads and reloads, and verify clean shutdown even if the host exits during startup or terminates abruptly. They also check a pre-existing manual server and the missing and disabled bundle cases. For an in-game check, start X4 with port 8474 free, check the PID in the companion log, run `/reloadui`, verify the same PID still serves GalNet News, then quit X4 and confirm the process exits. Repeat with a manual server and check that it stays up.

The native tests use simulated game callbacks. Bridge tests use an isolated test channel. The newsroom tests use temporary databases and simulated model responses. These checks cannot confirm in-game performance, stability or model quality.

To check priority surveys, watch for a transition into an assault. The sector card should show **Priority survey** followed by the count time, then switch to the next newer regular reading. Confirm that `collection.localTime` advances, `collection.fleetTime` continues on the regular cadence and neither collection error counter increases.

For an in-game check, load a save and let the clock advance. Check that `/snapshot` reports `bridgeVersion` of `1.16` and that `owners` includes quiet and unclaimed sectors within the first few polls. Compare the keys against the named map sectors for the installed expansions. Verify that the combat and economy feed becomes active. Compare a qualifying battle or loss with the in-game map and check the reported faction, sector and approximate value before saving. Compare a station's current cargo, target and delivery reservations against the latest reading for the ware and check for a clear reading after a shortage ends. Look for `GalNetWatch` errors in `debuglog.txt` and repeat after a reload.

For collection checks, verify that `collection.available` is true and the two gap counters stay at zero. Allow a full sector sweep for `fleetTime` and a full faction survey for `forceTime`. Compare a known small ship completion against `ship_launch`. Turn debug logging on and check that `performance` appears in the snapshot. Turn it off again and check that it disappears.
