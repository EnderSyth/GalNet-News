# GalNet for X4: Foundations

GalNet is a news service, tactical map and war room for [X4: Foundations](https://www.egosoft.com/games/x4/info_en.php). It watches your game and writes reports about what happens in it: battles, lost ships and stations, sectors that change hands, invasions, shortages, diplomacy and new stations. You read them in a web browser, on a second screen, a tablet or in the Steam overlay.

- **Front page and reports:** the most important stories first, with the figures behind them. Follow one faction or the whole galaxy.
- **Full map:** X4's own icons, the ships and stations you can see, plans and reports.
- **Combat:** losses and kills by faction, fleet strength, war balance and invasions.
- **Trade:** risk for your traders by sector, shortages and local opportunities.
- **History that follows your saves:** load an older save and its reports come back.

GalNet only reads the game. It gives no orders and changes nothing in your save.

## Requirements

| | |
| --- | --- |
| Game | X4: Foundations **9.00, build 634655**. Tested with the Steam version on Windows. |
| System | Windows 10 or 11, 64-bit |
| Mod loader | [X4Native](https://github.com/eg3r/X4Native) by eg3r, built for the same game build |
| Game setting | Protected UI Mode **off** |

> **Use X4Native for X4 9.00 build 634655.** The June 2026 X4Native release targets build 611726 and may be incompatible with 634655. We tested GalNet with X4Native built for 634655. Use the unofficial build supplied with GalNet or a matching official release from eg3r when available.

DLCs are optional.

## Install

1. Download `GalNet-1.15.zip` and `X4Native-900-634655-for-GalNet.zip` from the latest release. Skip the second file if you already have X4Native for build 634655.
2. Close X4.
3. In Steam, right-click **X4: Foundations** and select **Manage > Browse local files**. Open the `extensions` folder. Create it if it does not exist.
4. Extract both ZIP files into `extensions`. **Extract All** in Windows suggests a new folder named after the ZIP file. Remove that last part, so that the path ends with `extensions`. These two files must exist afterwards:

   ```text
   X4 Foundations\extensions\x4native\content.xml
   X4 Foundations\extensions\galnet_bridge\content.xml
   ```

   If you see `extensions\GalNet-1.15\galnet_bridge` instead, move `galnet_bridge` up into `extensions`. X4 does not look any deeper.
5. Start X4 and open **Settings > Extensions**. **X4Native** and **GalNet Bridge** must be on. Set **Protected UI Mode** to **Off**. X4 warns you about this, because the setting protects your PC from harmful mods. X4Native cannot load with it, so turn it off only if you trust the mods you use.
6. Quit X4, start it again and load a game.
7. Open <http://127.0.0.1:8474/> in a browser on the same PC and bookmark it. In the Steam overlay, press Shift+Tab and use its web browser.

**Live** at the top means that GalNet receives your game. The first reports appear after a few minutes, because GalNet reports changes from the moment you start it. Fleet counts and trade risk take longer to fill in.

## Troubleshooting

**The page does not open.** The GalNet program starts together with the game, so the page only exists while X4 runs. If X4 is running, go through this list:

1. Is **Protected UI Mode** off, and did you restart X4 afterwards?
2. Are both extensions on and in the right folders? See step 4 above.
3. Does the game build match? Check the X4 start menu. GalNet 1.15 and the supplied X4Native build target 9.00 build 634655.
4. Did Windows or your antivirus block a file? See below.
5. Is another program using port 8474? Set the Windows environment variable `GALNET_PORT` to another number, such as `8480`, restart Steam and X4, and use that number in the address.

**The page opens but shows Demo.** Load a game and let the clock run for a few seconds.

**The page shows Stale.** The game has not sent anything for ten seconds. This is normal on loading screens and after you quit.

**The logs tell you more.** Attach them when you report a problem.

| Log | Shows |
| --- | --- |
| `Documents\Egosoft\X4\<number>\x4native\x4native.log` | Whether X4Native loaded. If this file does not exist, check Protected UI Mode and step 4. |
| `Documents\Egosoft\X4\<number>\x4native\galnet_bridge\galnet_bridge.log` | Whether GalNet started with the game. If you see `GalNet disabled: incompatible SDK or missing game function`, check that X4Native and GalNet both target your game build. |
| `%LOCALAPPDATA%\GalNet\companion.log` | Problems with the page or the history |

**Smart App Control.** This Windows 11 feature can block programs that are not signed and that Microsoft does not know yet. GalNet and X4Native are not signed. It is often on for new PCs. See **Windows Security > App & browser control > Smart App Control**. If it blocks a file, please report which one, and leave the protection on. Windows [offers no exception for a single app](https://support.microsoft.com/windows/smart-app-control-faq-285ea03d-fa88-4d56-882e-6698afdb7003), and turning it off lowers the protection of the whole PC.

**Antivirus.** `GalNet.exe` is a Python program packed with PyInstaller. Some scanners distrust every program made this way. You can compare your download with `SHA256SUMS.txt` from the release, or [build it yourself](#build-from-source).

**X4 won't start after an update.** Check whether GalNet and X4Native support the new build. With X4 closed, temporarily move `extensions\x4native` and `extensions\galnet_bridge` outside the game folder and try starting X4 again. Other mods that depend on X4Native will also be unavailable during this check.

**The history cannot be opened.** Close X4. Make sure that the disk has free space. If the log still reports an error, move all files that start with `galnet.sqlite3` from `%LOCALAPPDATA%\GalNet` to another folder. GalNet then starts a new history. Keep the files together if you want to use them again.

## Phone and tablet

Turn on **Phone and tablet access** for GalNet Bridge under **Settings > Extensions**, then restart X4. Windows asks whether `GalNet.exe` may use your network. Allow private networks only. GalNet shows the address for your phone under your situation, below the map. It is off by default, and you should leave it off on networks that you share with strangers. [More about this](galnet/README.md#phones-and-tablets)

## Update

1. Close X4.
2. Delete `extensions\galnet_bridge`.
3. Extract the new version. If the release has a new X4Native file, replace `extensions\x4native` in the same way.

Your history is in `%LOCALAPPDATA%\GalNet` and stays.

## Uninstall

Close X4 and delete `extensions\galnet_bridge`. Also delete `extensions\x4native` if no other mod needs it, and turn Protected UI Mode on again. Your saves keep working. GalNet stores nothing in them.

The folder `%LOCALAPPDATA%\GalNet` holds your news history. Keep it if you may come back to GalNet. Deleting it cannot be undone.

## Privacy

GalNet does not connect to the internet and collects nothing about you. It reads the running game and your X4 saves, and keeps its history in `%LOCALAPPDATA%\GalNet`. Only your own PC can open the page unless you turn on access for phones and tablets.

GalNet writes all reports by fixed rules. You can have an AI model that runs in [Ollama](https://ollama.com/) reword them. This is off by default. If you turn it on and choose a cloud model there, the text of the reports leaves your PC. [How to turn it on](galnet/README.md#optional-ai-editor)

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

GalNet's code is under the [MIT License](LICENSE). See [CREDITS.md](CREDITS.md) for the projects it uses.

X4: Foundations belongs to Egosoft. GalNet is a fan project and is not affiliated with or endorsed by Egosoft.
