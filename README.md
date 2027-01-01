<p align="center">
  <img src="docs/icon.png" alt="" width="160">
</p>

<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/wordmark-dark.svg">
    <img src="docs/wordmark.svg" alt="Lethargia" width="276">
  </picture>
</h1>

<p align="center">
  An all-in-one Мod Hub for <strong>Wuthering Waves</strong> and <strong>Silver Palace</strong><br>
  Created by <a href="https://github.com/leftbygod">leftbygod</a> · English and Russian
</p>

> [!WARNING]
> **Download and use Lethargia at your own risk.** This is my personal hobby project. AI generated all of the code. Bugs may break your mod setup (the chance is quite small, but it’s still important to keep this in mind). Back up your mods and settings before trying it.
>
> I only work on Lethargia when I need to, so updates will be rare and some bugs may never be fixed. I have no plans to distribute future builds outside GitHub.

Install mod loaders, add your mods and launch the game from Lethargia. The first-run wizard sets up XXMI with WWMI for Wuthering Waves or Aurora for Silver Palace.

Manage character libraries, switch between mod presets, edit supported hotkeys and keep an interactive map open over the game. Lethargia runs in the system tray and uses separate libraries for each game.

## Getting started

1. Download **Lethargia-Setup.exe** from [GitHub Releases](https://github.com/leftbygod/lethargia/releases). Choose an empty or new folder with write access. Lethargia starts automatically.
2. Use **Auto-detect** or **Browse** to locate games and existing loaders. Select the components you need. Leave a selected loader’s folder blank to install it. Existing XXMI installations need WWMI.
3. Choose a game, open **Library** and select **Add** to import a mod. You can also browse GameBanana or choose an existing library in **Settings**.
4. Select **Play** after the game folder and loader are configured. Select **Without mods** to launch directly from the game folder. Open **Settings → Installation** to access the loaders and available game launchers. To change the interface language, select **English** or **Русский** in Settings and restart.

| Game | Loader | Default library |
| --- | --- | --- |
| Wuthering Waves | XXMI with WWMI, optional WuWa Mod Fixer | `Mods/WuWa` |
| Silver Palace | Aurora | `Mods/SilverPalace` |

For Silver Palace, Lethargia connects the library through an `AuroraMods` folder link in the game directory. Windows may ask for permission. The wizard can reuse an existing AuroraMods library. If both libraries contain mods, select the existing library in Settings first.

## Library and previews

- Import ZIP, 7z, RAR and supported PAK files. Group mods by character, save presets and keep source links with each mod.
- Open **Downloads** and use its settings to choose what happens after a successful install from that tab. Lethargia keeps the archive by default. You can move it to **Removed mods** for recovery or delete it permanently. This setting applies to both games.
- Use the author's cover, choose a local image or view a generated preview. Previews depend on the geometry and textures included in the mod. Some models may show missing parts or approximate colors.
- Select **3D** on a Wuthering Waves mod card to rotate and zoom the model. Try supported switches and forms in the preview without changing the mod. The viewer requires hardware-accelerated WebGL 2 or WebGPU.
- WuWa previews share the same interpretation of INI commands, geometry and materials. Missing textures can leave parts gray. The viewer labels approximate eye materials.
- Cached previews appear while other models are rendering. Lethargia reuses them across updates when the relevant mod files and rendering rules are unchanged.
- For Silver Palace, mod cards display declared Silver Palace Framework (SPF) v1 hotkeys, toggles and public settings. Lethargia reads the declarations without running mod scripts.
- Review conflicting enabled mods and restore backed-up removals through **Settings → Removed mods**.
- For supported WuWa mods, create an interactive panel from the mod card. In-game bindings depend on the mod and its loader.

## A personal note on the WuWa renderer (written for v0.2.0.5)

My renderer is still pretty rough. I haven't found a reliable way to tell which texture belongs on every part of a model. Complex mods can look obviously wrong, and even some simpler ones do. Some mods use textures straight from the game. The viewer can't see those textures, so it shows the affected parts in gray. I've tested a fairly large library of mods, and the renderer gets a lot of them right.

I've been thinking about a new way to read and display meshes. I work with AI on this project, and I have no idea yet how accurate that approach would be. Developing and training a model specifically for this task is another possibility. This is purely a hobby, and I have neither the time nor the money to take that on.

I expect rendering to be much easier with DX12. Once Overtone is updated and its source code is available, I think there's a good chance these problems will go away.

**P.S.** My renderer is a long way from perfect, and I make no claims to the contrary. I hope to keep improving it little by little so it can handle as many different texture setups as possible. I have no idea when I'll get there. I'm not even sure anyone uses this app, so I'm mostly writing this for my future self.

## Shortcuts

| Shortcut | Action |
| --- | --- |
| **Alt + Shift + M** | Toggle the quick mod panel |
| **Alt + Shift + K** | Toggle the map for the active game |
| **Ctrl + Alt + F8** | Toggle a generated WuWa mod panel in-game |
| **Alt + left click** | Use a button on that panel |

Keep Lethargia running in the tray. Use windowed or borderless mode for overlays. Drag the map by its title bar and resize it from any edge or corner. The overlay shares the Map tab's browser session and progress.

WuWaBase progress codes are saved locally. Silver Palace Interactive Map supports JSON import and export, with optional autosave in `Exports`.

## Downloads

The downloads window opens when a mod transfer starts. Use the controls on each row to pause, resume, cancel or retry. Closing the window keeps transfers running. Reopen it from Downloads. If a server cannot resume a transfer, retry starts a new request. An expired link may require a fresh download from the site.

## Local data and updates

Stable builds check GitHub for Lethargia updates. To move from an older local Alpha to Stable, run the Stable installer manually and update the existing folder. Alpha builds skip public app updates.

The updater treats `0.1.6` and `0.1.6.0` as the same version. It recognizes `0.1.6.1` as a newer build.

Settings, browser sessions, downloads and backups are kept in the installation folder by default. To update manually, exit through the tray, run the new installer, select your existing Lethargia folder and confirm **Update**. Stable checks public GitHub releases at startup after initial setup. By default it asks before installing an update. Enable automatic installation in Settings to let Lethargia update and restart itself when idle. Select **Check for updates** in Settings to check manually without saving pending edits or closing Settings. Manual checks ask before installing updates. The app verifies the installer size and SHA-256 digest and keeps a backup of the previous version.

## Build

Windows x64, CPython 3.14.10, .NET Framework 4.8 with its C# compiler. Use a fresh checkout, a virtual environment and a new output directory outside the checkout.

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements.txt
.\.venv\Scripts\python.exe build.py ..\build-010
New-Item -ItemType Directory -Force ./Engines
Copy-Item ../build-010/Lethargia/Engines/ModelCover.exe ./Engines/
$env:PYTHONPATH = (Resolve-Path .\src).Path
.\.venv\Scripts\python.exe -m unittest discover -s tests
```

The build produces a single Lethargia-Setup.exe. The output directory also holds intermediate files. Stable releases use tags such as `v0.1.0` and the exact asset name `Lethargia-Setup.exe`.

## License and credits

The [Lethargia License 1.0](LICENSE) covers the original code. You may use, modify and share it free of charge for noncommercial purposes. Commercial distribution is allowed only for substantially reworked versions that credit leftbygod as the original author and provide a visible link to https://github.com/leftbygod/lethargia. Original copies and minor modifications may only be shared free of charge for noncommercial purposes. Third-party components retain their own licenses.

[leftbygod](https://github.com/leftbygod) designed the project, directed development and tested the results. OpenAI's [ChatGPT](https://chatgpt.com/) and [Codex](https://openai.com/codex/) generated the code and helped with debugging, documentation and visual materials.

Open **About and credits** from the sidebar for the author's profile, source code, releases, issue tracker and component credits.

See the [third-party notices](THIRD_PARTY_NOTICES.md) for asset credits, component licenses and service links. See the [changelog](CHANGELOG.md) for version history.
