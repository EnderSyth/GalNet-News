GalNet News 1.15 for X4: Foundations 9.00

GalNet News is a news service, tactical map and war room for X4. It runs in your web browser,
on a second screen, a tablet or the Steam overlay.

YOU NEED
- Windows 10 or 11 (64-bit) and X4: Foundations 9.00, build 634655, from Steam.
- X4Native for build 634655. The June 2026 release targets build 611726 and may be
  incompatible with 634655. Use X4Native-900-634655-for-GalNet.zip from the GalNet News
  download page or a matching official X4Native release when available.

INSTALL
1. Close X4.
2. In Steam, right-click X4: Foundations > Manage > Browse local files.
3. Open the "extensions" folder. Create it if it does not exist.
4. Extract both ZIP files there. "Extract All" in Windows suggests a new folder named after
   the ZIP file. Remove that part, so that the path ends with "extensions". You should now
   have these two files:
     extensions\x4native\content.xml
     extensions\galnet_bridge\content.xml
5. Start X4 and open Settings > Extensions. Check that X4Native and GalNet News are on.
   Turn Protected UI Mode off. X4Native cannot load with it.
6. Restart X4 and load a game.
7. Open http://localhost:8474/ in your browser.

The first reports appear after a few minutes of play.

UPDATE
Close X4. Delete extensions\galnet_bridge, then extract the new version. Your news history
is stored elsewhere and stays.

UNINSTALL
Close X4. Delete extensions\galnet_bridge. Delete extensions\x4native too if no other mod
uses it. Your saves still work without them.
The folder %LOCALAPPDATA%\GalNet holds your news history. Keep it if you may come back to
GalNet News. Deleting it cannot be undone.

PRIVACY
GalNet News does not connect to the internet. The page is only available on your own PC unless you
turn on "Phone and tablet access" in X4.

HELP
If the page does not open, check Protected UI Mode, the two folders above and your game build.
Smart App Control in Windows 11 can block programs that are not signed, such as GalNet News and
X4Native. See Troubleshooting on the GalNet News page on GitHub for this and more.

The licences of the bundled software are in the "licenses" folder.
GalNet News is a fan project. It is not affiliated with or endorsed by Egosoft.
