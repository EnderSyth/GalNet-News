<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="design/logo/galnet-news.svg">
    <img src="design/logo/galnet-news-light.svg" alt="GalNet News" width="322" height="80">
  </picture>
</h1>

<p align="center"><strong>Live news, tactical maps and faction intelligence for X4: Foundations</strong></p>

<p align="center">
  <a href="#screenshots">Screenshots</a> ·
  <a href="#requirements">Requirements</a> ·
  <a href="#install">Install</a> ·
  <a href="galnet/README.md">Player guide</a> ·
  <a href="galnet/README.md#optional-ai-editor">Optional AI editor</a> ·
  <a href="#troubleshooting">Troubleshooting</a>
</p>

GalNet News turns events in your [X4: Foundations](https://www.egosoft.com/games/x4/info_en.php) game into a live front page. Follow a battle from the first attack to the last retreat, see which sectors changed hands and find stations short of the wares in your hold.

Open it in a browser on a second screen, a tablet or the Steam overlay. Your news history follows your saves. GalNet News reads the game without issuing orders or changing your save.

Under **Economy**, **Wares** shows what stations are missing, who makes it and what those factories wait for. **Factories** compares the production lines of each faction and their use of energy, minerals, gases and scrap. **Trade balance** shows recorded sales and purchases between factions.

## Screenshots

**The battle for Family Zhin.** After nearly five hours of attacks, Zyarth still holds the sector. The report traces the heaviest assault minute by minute and shows where the Xenon lost 242 ships.

[![GalNet News front page with the battle timeline, Family Zhin highlighted on the map and a comparison of wartime losses](design/screenshots/reports.png)](design/screenshots/reports.png)

| Fleet strength | Trade opportunities |
| --- | --- |
| [![Combat ships by faction and size, with concentrations of warships on the map](design/screenshots/strength.png)](design/screenshots/strength.png) | [![Station shortages ranked by estimated value, with demand marked in green](design/screenshots/opportunities.png)](design/screenshots/opportunities.png) |
| Compare fleets by ship size and see where each faction has massed its warships. | Look up a ware, find stations running short and check the risk in each sector. |
| **Faction profiles** | **Galaxy map** |
| [![Teladi Company profile showing its wars, shortages and 20 sectors highlighted in yellow](design/screenshots/profile.png)](design/screenshots/profile.png) | [![Full galaxy map with gate connections and sectors ranked by report count](design/screenshots/galaxy.png)](design/screenshots/galaxy.png) |
| Pick a faction to follow its wars, economy, territory and latest reports. | Select a sector to read its reports. In a live game, zoom in to see ships and stations you can detect. |

These screenshots show the earlier 1.15 layout in a replay of one game session. Version 1.16 reorganizes the pages and adds new economy views. The replay has no live ship positions. Select any image to see it full size.

## Requirements

| | |
| --- | --- |
| Game | X4: Foundations **9.00, build 634655**. Tested with the Steam version on Windows. |
| System | Windows 10 or 11, 64-bit |
| Mod loader | [X4Native](https://github.com/eg3r/X4Native) by eg3r, built for the same game build |
| Game setting | Protected UI Mode **off** |

> **Use X4Native for X4 9.00 build 634655.** The June 2026 X4Native release targets build 611726 and may be incompatible with 634655. We tested GalNet News with X4Native built for 634655. Use the unofficial build supplied with GalNet News or a matching official release from eg3r when available.

DLCs are optional.

## Install

1. Download `GalNet-1.16.zip` and `X4Native-900-634655-for-GalNet.zip` from the latest release. Skip the second file if you already have X4Native for build 634655.
2. Close X4.
3. In Steam, right-click **X4: Foundations** and select **Manage > Browse local files**. Open the `extensions` folder. Create it if it does not exist.
4. Extract both ZIP files into `extensions`. **Extract All** in Windows suggests a new folder named after the ZIP file. Remove that last part, so that the path ends with `extensions`. These two files must exist afterwards:

   ```text
   X4 Foundations\extensions\x4native\content.xml
   X4 Foundations\extensions\galnet_bridge\content.xml
   ```

   If you see `extensions\GalNet-1.16\galnet_bridge` instead, move `galnet_bridge` up into `extensions`. X4 does not look any deeper.
5. Start X4 and open **Settings > Extensions**. **X4Native** and **GalNet News** must be on. Set **Protected UI Mode** to **Off**. X4 warns you about this, because the setting protects your PC from harmful mods. X4Native cannot load with it, so turn it off only if you trust the mods you use.
6. Quit X4, start it again and load a game.
7. Open <http://localhost:8474/> in a browser on the same PC and bookmark it. In the Steam overlay, press Shift+Tab and use its web browser.

**Live** at the top means that GalNet News receives your game. The first reports appear after a few minutes, because GalNet News reports changes from the moment you start it. Fleet counts and trade risk take longer to fill in.

## Troubleshooting

**The page does not open.** The GalNet News program starts together with the game, so the page only exists while X4 runs. If X4 is running, go through this list:

1. Is **Protected UI Mode** off, and did you restart X4 afterwards?
2. Are both extensions on and in the right folders? See step 4 above.
3. Does the game build match? Check the X4 start menu. GalNet News 1.16 and the supplied X4Native build target 9.00 build 634655.
4. Did Windows or your antivirus block a file? See below.
5. Is another program using port 8474? Set the Windows environment variable `GALNET_PORT` to another number, such as `8480`, restart Steam and X4, and use that number in the address.

**The page opens but shows Demo.** Load a game and let the clock run for a few seconds.

**The page shows Stale.** The game has not sent anything for ten seconds. This is normal on loading screens and after you quit.

**The logs tell you more.** Attach them when you report a problem.

| Log | Shows |
| --- | --- |
| `Documents\Egosoft\X4\<number>\x4native\x4native.log` | Whether X4Native loaded. If this file does not exist, check Protected UI Mode and step 4. |
| `Documents\Egosoft\X4\<number>\x4native\galnet_bridge\galnet_bridge.log` | Whether GalNet News started with the game. If you see `incompatible SDK or missing game function`, check that X4Native and GalNet News both target your game build. |
| `%LOCALAPPDATA%\GalNet\companion.log` | Problems with the page or the history |

**Smart App Control.** This Windows 11 feature can block programs that are not signed and that Microsoft does not know yet. GalNet News and X4Native are not signed. It is often on for new PCs. See **Windows Security > App & browser control > Smart App Control**. If it blocks a file, please report which one, and leave the protection on. Windows [offers no exception for a single app](https://support.microsoft.com/windows/smart-app-control-faq-285ea03d-fa88-4d56-882e-6698afdb7003), and turning it off lowers the protection of the whole PC.

**Antivirus.** `GalNet.exe` is a Python program packed with PyInstaller. Some scanners distrust every program made this way. You can compare your download with `SHA256SUMS.txt` from the release, or [build it yourself](#build-from-source).

**X4 won't start after an update.** Check whether GalNet News and X4Native support the new build. With X4 closed, temporarily move `extensions\x4native` and `extensions\galnet_bridge` outside the game folder and try starting X4 again. Other mods that depend on X4Native will also be unavailable during this check.

**The history cannot be opened.** Close X4. Make sure that the disk has free space. If the log still reports an error, move all files that start with `galnet.sqlite3` from `%LOCALAPPDATA%\GalNet` to another folder. GalNet News then starts a new history. Keep the files together if you want to use them again.

## Phone and tablet

Turn on **Phone and tablet access** for GalNet News under **Settings > Extensions**, then restart X4. Windows asks whether `GalNet.exe` may use your network. Allow private networks only. GalNet News shows the address for your phone under your situation, below the map. It is off by default, and you should leave it off on networks that you share with strangers. [More about this](galnet/README.md#phones-and-tablets)

## Update

1. Close X4.
2. Delete `extensions\galnet_bridge`.
3. Extract the new version. If the release has a new X4Native file, replace `extensions\x4native` in the same way.

Your history is in `%LOCALAPPDATA%\GalNet` and stays.

## Uninstall

Close X4 and delete `extensions\galnet_bridge`. Also delete `extensions\x4native` if no other mod needs it, and turn Protected UI Mode on again. Your saves keep working. GalNet News stores nothing in them.

The folder `%LOCALAPPDATA%\GalNet` holds your news history. Keep it if you may come back to GalNet News. Deleting it cannot be undone.

## Privacy

GalNet News runs offline by default. It reads the running game and your X4 saves, and keeps its history in `%LOCALAPPDATA%\GalNet`. Only your own PC can open the page unless you turn on access for phones and tablets.

## Optional AI editor

**Off by default.** GalNet writes every report locally. You can opt into Claude Code or Codex CLI for research and rewriting on the default front page. You can compare each edit with its original. A separate Ollama option supports local models.

Enabling a hosted editor sends game evidence, including custom names and intelligence, to your provider. Requests use your account and may incur charges. [Connect Claude Code or Codex CLI, check that it works, or turn it off](galnet/README.md#optional-ai-editor).

## How it works

The [guide](galnet/README.md) explains every page, the rules behind the reports and the known limits. In short, the mod reads the game with X4's Mission Director and a small C++ library that X4Native loads. It hands the readings to `GalNet.exe`, which writes the reports and serves the page. The work inside the game is spread over many frames.

## Build from source

You need Windows, PowerShell 7, Git, Python 3.11 or newer (64-bit), Node.js 22 or newer, and Visual Studio 2022 or newer with the C++ tools. You also need the game, because X4Native's build looks for it.

1. Set your game folder in `config.json`.
2. Run the following from the repository folder.

```powershell
./tools/Build-Release.ps1
```

This downloads X4Native and PyInstaller, builds everything, runs the tests and writes the ZIP files to `build/release`. See [Data and checks](galnet/README.md#data-and-checks) for single steps.

## Report a problem

Open an issue with your X4 version and build, the three logs above and what you were doing. The logs contain folder names from your PC, which can include your Windows user name. Remove it if you want.

## License

GalNet News is available under the [MIT License](LICENSE). See [CREDITS.md](CREDITS.md) for the projects it uses.

X4: Foundations belongs to Egosoft. GalNet News is a fan project and is not affiliated with or endorsed by Egosoft.
