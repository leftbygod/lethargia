# Changelog

## 0.1.6.19 Alpha

- WuWa previews and the 3D Viewer share an ordered INI interpreter and scene model.
- Resolve nested commands, scoped resources, form selectors, independent switches and per-draw buffer bindings. Keep untextured surfaces gray.
- Include vertex positions in geometry reuse checks, retain shared textures across material changes and clean up temporary buffers when a worker is cancelled.

## 0.1.6.17 Alpha

- The downloads window now uses Lethargia's title bar, cards and progress indicators. It shows how to reopen downloads after closing the window.
- Remove from list clears a finished entry from the window and keeps the file on disk.

## 0.1.6.15 Alpha

- A separate downloads window shows progress, transfer speed and status for both games. Pause, resume, cancel or retry each transfer.
- Lethargia checks completed downloads before importing them. On exit, confirm cancellation of active transfers. The current installation finishes safely.
- Stable builds use public GitHub releases. Alpha builds require a local Alpha installer.

## 0.1.6.2

- After an in-app update, Lethargia shows a one-time note from leftbygod about the project's future. Acknowledging the note keeps it dismissed across subsequent updates.

## 0.1.6.1

- Centralized English and Russian interface text, including tooltips, dialogs, notifications and progress messages.
- Added a language registry for future translations. Missing entries fall back to English. Mod names and external data stay as supplied.

## 0.1.6

- The updater now supports three-part releases and four-part builds. This release installs as 0.1.6.0 and can receive subsequent builds such as 0.1.6.1.
- Fixed Silver Palace presets and toggles when PAK files in different folders share a name and only one has a matching SPF configuration.
- Retry color previews after temporary rendering failures in both games.
- Refresh WuWa previews when additional mesh buffers, including IB and VB files, change.

## 0.1.5

- Show cached previews immediately in both games. Render color first, with monochrome on demand or as a fallback. Run Silver Palace model and hotkey scans in a low-priority process and clean up obsolete generated previews after seven days.

- Choose how Downloads handles successfully installed archives in both games. Keep them, delete them permanently, or move them to Removed mods. Existing downloads can be selected for recovery storage separately.
- Read Silver Palace Framework v1 mod declarations and display hotkeys, toggle states and public settings. Support paired PAK and INI files and standalone configurations.
- Improved Silver Palace body selection, outfit visibility and texture matching. Show a monochrome preview when too few color textures are available.

## 0.1.4

- Select **Without mods** to launch either game directly from its configured folder.
- Auto-detect games and existing XXMI and Aurora installations, including loaders in another Lethargia folder. Browse for custom paths or open the loaders and game launchers from Installation.
- Run the new installer in an existing Lethargia folder to update in place. The installer preserves user data and backs up the previous application files.

## 0.1.3

- WuWa previews now retry after a mod folder is renamed, ignore empty cache entries and respect the order of diffuse texture bindings.
- Silver Palace previews support larger meshes and combine compatible body, hair and face geometry. Missing face geometry can come from another mod in the same character group with a matching skeleton.
- Improved Silver Palace menu key detection, including bracket keys and panel shortcuts.

## 0.1.2

- Fixed WuWa color previews for mods updated by WuWa Mod Fixer. Lethargia now reads dHash texture bindings and resolves namespaced resources in separate INI files.

## 0.1.1

- Check for updates from Settings without saving pending edits or closing the dialog.
- Updated the Lethargia License to require both author credit and a visible project link for commercial distribution of substantially reworked versions.

## 0.1.0

First version of Lethargia for Windows x64.

- Single-file installer and a first-run wizard for XXMI, WWMI, Aurora and WuWa Mod Fixer.
- Separate mod libraries for Wuthering Waves and Silver Palace, with presets, favorites, conflict indicators and backups.
- Mod imports, source links, GameBanana browsing and bookmarks.
- Generated model previews, custom covers, supported hotkey editing and interactive WuWa panels.
- Tray controls and a resizable map overlay with progress backups for both games.
- English and Russian interfaces, component updates and verified downloads for stable app updates.
- An About and credits panel with links to the author, releases, issue tracker, licenses and acknowledgements.
