# Changelog

## 0.2.1

- Restored update discovery for older Stable installations, including v0.1.2, by using a three-part release tag. The application features are the same as in v0.2.0.5.

## 0.2.0.5

- Improved WuWa texture selection in static previews and the 3D Viewer. Shared atlases now require evidence from active material bindings before they can be used across meshes.
- Fixed resource name collisions between INI files, texture lookups across linked meshes and diagnostics for attached geometry.
- Improved form and switch handling, including texture changes between active passes.

## A personal note on the WuWa renderer (written for v0.2.0.5)

My renderer is still pretty rough. I haven't found a reliable way to tell which texture belongs on every part of a model. Complex mods can look obviously wrong, and even some simpler ones do. Some mods use textures straight from the game. The viewer can't see those textures, so it shows the affected parts in gray. I've tested a fairly large library of mods, and the renderer gets a lot of them right.

I've been thinking about a new way to read and display meshes. I work with AI on this project, and I have no idea yet how accurate that approach would be. Developing and training a model specifically for this task is another possibility. This is purely a hobby, and I have neither the time nor the money to take that on.

I expect rendering to be much easier with DX12. Once Overtone is updated and its source code is available, I think there's a good chance these problems will go away.

**P.S.** My renderer is a long way from perfect, and I make no claims to the contrary. I hope to keep improving it little by little so it can handle as many different texture setups as possible. I have no idea when I'll get there. I'm not even sure anyone uses this app, so I'm mostly writing this for my future self.

## 0.2.0

- Open the 3D Viewer from a Wuthering Waves mod card. Rotate and zoom the model, select supported forms and try switches without editing the mod.
- Static previews and the viewer now share a WuWa scene reader. It follows nested INI commands, scoped resources and per-draw buffer and texture bindings.
- The viewer keeps controls available when every part starts hidden. It refreshes the first frame after the window becomes visible and renders on demand.
- Improved material selection for multi-pass shaders and separate objects. Missing textures can leave surfaces gray. Approximate eye materials are labeled.
- A malformed INI no longer prevents the menu from reading other files in the mod.
- The manual installer can update an older local Alpha installation to Stable. Public automatic updates remain limited to Stable.

## 0.1.6.16

- The downloads window now uses Lethargia's title bar, cards and progress indicators. It shows how to reopen downloads after closing the window.
- Remove from list clears a finished entry from the window and keeps the file on disk.

## 0.1.6.14

- A separate downloads window shows progress, transfer speed and status for both games. Pause, resume, cancel or retry each transfer.
- Lethargia checks completed downloads before importing them. On exit, confirm cancellation of active transfers. The current installation finishes safely.
- Stable builds use public GitHub releases. Alpha builds require a local Alpha installer.

## 0.1.6.12

- Silver Palace previews now read larger IoStore tables (TOC) and 16 KiB blocks. The reader limits expansion of shared mesh data.
- Silver Palace mod cards now show alternative menu shortcuts listed in mod instructions, including F7 and the backtick key.
- Color previews require matching textures and material assignments. When those are missing, Lethargia can still show a monochrome model.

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
