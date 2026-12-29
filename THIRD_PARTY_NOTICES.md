# Lethargia — third-party notices

Lethargia is an independent project by [leftbygod](https://github.com/leftbygod). Names identify compatible games, tools and services.

## WuWa 3D viewer

[Three.js 0.180.0](https://www.npmjs.com/package/three/v/0.180.0), including OrbitControls, © 2010–2025 Three.js authors. MIT license in [viewer/LICENSE](viewer/LICENSE). The installed copy is in flat/viewer.

## Files in this repository

- Google Material Design Icons, Rounded, Apache-2.0. Original PNGs from [Google](https://github.com/google/material-design-icons), tinted at runtime. [Apache 2.0](flat/Material.txt) · [Asset sources](flat/Credits.txt).
- Nunito, The Nunito Project Authors, SIL Open Font License 1.1. [Font](https://github.com/google/fonts/tree/main/ofl/nunito) · [OFL](flat/OFL.txt).
- The README wordmark uses outlines from Great Vibes, copyright 2015 The Great Vibes Pro Project Authors. [Font and license](https://github.com/google/fonts/tree/main/ofl/greatvibes) · [SIL Open Font License 1.1](https://openfontlicense.org/).
- Banana, U+1F34C, Twemoji contributors, [graphics](https://github.com/jdecked/twemoji/blob/main/assets/72x72/1f34c.png), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The PNG is unchanged. The application tints it for display. [License](flat/Twemoji.txt).
- The Lethargia portrait and application icon were created for the project using a visual reference from Wuthering Waves. The game and its characters belong to their respective rights holders.

## Optional downloads

The first-run wizard fetches these separately from their authors' GitHub releases. The installer contains none of those packages.

- SpectrumQT · [XXMI Launcher](https://github.com/SpectrumQT/XXMI-Launcher), [WWMI](https://github.com/SpectrumQT/WWMI-Package), [XXMI Updater](https://github.com/SpectrumQT/XXMI-Updater-Package) — GPL-3.0.
- [XXMI Libraries](https://github.com/SpectrumQT/XXMI-Libs-Package/blob/master/COPYING.txt) · [3Dmigoto](https://github.com/bo3b/3Dmigoto) and Nektra Deviare-InProcess, GPLv3. Individual shaders and other bundled files may have separate rights.
- Moonholder · [WuWa Mod Fixer](https://github.com/Moonholder/Wuwa_Mod_Fixer) — GPL-3.0.
- Daturaxoxo and Aurora Team · [Aurora](https://github.com/Daturaxoxo/Aurora/blob/main/LICENSE) — Aurora Application License 1.2, source available, non-commercial.

## Services

[GameBanana](https://gamebanana.com/) provides catalog metadata and images. [WuWaBase](https://wuwabase.com/en/tools/interactive-map/) and [Silver Palace Interactive Map](https://silverpalaceinteractivemap.space/) are displayed as live websites. Their content, user mods, character art and game assets remain subject to their own terms.

[Nahida Desktop](https://github.com/myparsleycat/nahida-desktop) by myparsleycat and contributors (GPL-3.0) inspired the interface and preview workflow. Its `slot_diffuse.go` and `wwmi_atlas.go` informed the material and atlas handling.

## Build and runtime

Pinned versions are in [requirements.txt](requirements.txt). The build copies the Python license, wheel metadata and available license files to Licenses.

- [CPython](https://www.python.org/downloads/release/python-31410/) · PSF and bundled components.
- [OpenSSL 3.5.9](https://github.com/openssl/openssl/tree/openssl-3.5.9) · Apache-2.0. The Python runtime includes OpenSSL and libffi. See the accompanying license texts.
- Microsoft Visual C++ runtime DLLs are supplied by the Python and Qt distributions.
- [Qt for Python](https://doc.qt.io/qtforpython-6/licenses.html) · PySide6 Essentials, Addons, WebEngine and Shiboken6. [Qt WebEngine and Chromium](https://doc.qt.io/qt-6/qtwebengine-licensing.html) have additional third-party obligations. The application uses replaceable dynamic libraries. See [runtime notices and source links](licenses/README.md).
- [PyInstaller](https://pyinstaller.org/en/stable/license.html) · GPL with bootloader exception, and [hooks](https://github.com/pyinstaller/pyinstaller-hooks-contrib). Build tools only.
- py7zr, inflate64, multivolumefile, pybcj and pyppmd · LGPL-2.1 or later. PyCryptodomeX · BSD and public domain. rarfile · ISC. Pillow · MIT-CMU. psutil · BSD-3-Clause. Brotli and texttable · MIT.
- altgraph, pefile and setuptools · MIT. packaging · Apache-2.0 or BSD-2-Clause. pywin32-ctypes · BSD-3-Clause.
