"""Build from a clean checkout using Python 3.14 x64 on Windows."""
import argparse
import importlib.metadata as metadata
import os
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile
import struct

ROOT = Path(__file__).resolve().parent
CSC = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
VERSION = "0.2.0.5"
CHANNEL = "Stable"


def compile_cs(source, target, refs, *options):
    target.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([CSC, "/nologo", "/optimize+", "/platform:x64", "/codepage:65001",
                   "/out:" + str(target), *options,
                   *("/reference:" + ref + ".dll" for ref in refs), Path(source).resolve()], check=True)


def notices(app):
    folder = app / "Licenses"
    shutil.copytree(ROOT / "licenses", folder)
    shutil.copyfile(Path(sys.base_prefix) / "LICENSE.txt", folder / "Python.txt")
    for line in (ROOT / "requirements.txt").read_text().splitlines():
        name, version = line.split("==")
        package = metadata.distribution(name)
        if package.version != version:
            raise ValueError(f"{name} requires {version}")
        for item in package.files or ():
            if item.name == "LicenseRef-Qt-Commercial.txt":
                continue
            if ".dist-info/" in str(item) and ("licenses/" in str(item) or item.name.lower().startswith(("license", "copying", "notice"))):
                dest = folder / name / Path(*item.parts[1:])
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(item.locate(), dest)
        dest = folder / name / "METADATA.txt"
        dest.parent.mkdir(exist_ok=True)
        dest.write_text(package.read_text("METADATA"), encoding="utf-8")
    shutil.copyfile(ROOT / "LICENSE", folder / "LICENSE")
    credits = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf8")
    credits = credits.replace("](viewer/", "](../flat/viewer/")
    credits = credits.replace("](flat/", "](../flat/").replace("](licenses/README.md)", "](README.md)")
    (folder / "THIRD_PARTY_NOTICES.md").write_text(credits, encoding="utf8")


def build(output):
    if CHANNEL not in ("Stable", "Alpha"):
        raise ValueError("Invalid update channel")
    output.mkdir(parents=True)
    app = output / "Lethargia"
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--onedir",
                    "--noconsole", "--noupx", "--name", "Lethargia", "--icon", ROOT / "rounded.ico",
                    "--exclude-module", "PySide6.QtQuick", "--exclude-module", "PySide6.QtQuickWidgets",
                    "--specpath", output, "--workpath", output / "build",
                    "--distpath", output, "src/hub.py"], cwd=ROOT, check=True)
    compile_cs(ROOT / "src/ModelCover.cs", app / "Engines/ModelCover.exe", ["System.Drawing"])
    shutil.copytree(ROOT / "flat", app / "flat")
    shutil.copytree(ROOT / "viewer", app / "flat/viewer")
    shutil.copyfile(ROOT / "rounded.ico", app / "rounded.ico")
    (app / "version.txt").write_text(VERSION, encoding="ascii")
    (app / "_internal/channel.txt").write_text(CHANNEL, encoding="ascii")
    notices(app)
    return app


def installer(app):
    target = app.parent / "Lethargia-Setup.exe"
    payload = app.parent / "payload.zip"
    with zipfile.ZipFile(payload, "x", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for file in sorted(app.rglob("*")):
            # PyInstaller collects this optional GPL-only input plugin and its DLL automatically.
            if file.name.lower() in ("qtvirtualkeyboardplugin.dll", "qt6virtualkeyboard.dll"):
                continue
            if file.is_file() and not file.name.endswith(".debug.pak"):
                archive.write(file, file.relative_to(app).as_posix())
    compile_cs(ROOT / "tools/Setup.cs", target,
               ["System.Drawing", "System.Windows.Forms", "System.IO.Compression",
                "System.IO.Compression.FileSystem"], "/target:winexe",
               "/resource:" + str(ROOT / "flat/portrait.png") + ",portrait.png",
               "/resource:" + str(ROOT / "flat/Nunito.ttf") + ",Nunito.ttf",
               "/win32icon:" + str(ROOT / "rounded.ico"))
    with target.open("ab") as dest, payload.open("rb") as source:
        shutil.copyfileobj(source, dest)
        dest.write(struct.pack("<QQ", payload.stat().st_size, 0x31425548444F4D))
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path, help="New directory for the build")
    args = parser.parse_args()
    print(installer(build(args.output.resolve())))
