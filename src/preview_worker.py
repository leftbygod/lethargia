"""Low-priority preview process and cache maintenance."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

import modelcover as models
import library as lib


def run():
    if len(sys.argv) == 2:
        prune()
        return
    path = Path(sys.argv[2])
    if not path.is_relative_to(lib.SP):
        raise ValueError(path)
    lib.silver_keys(path)
    if sys.argv[3] == 'keys':
        return
    color = sys.argv[3] == 'color'
    if models.cached_preview(path, color):
        return
    if not models.build(path, color) and color:
        models.build(path, False)


def worker(*args):
    command = [sys.executable]
    if not getattr(sys, 'frozen', False):
        command.append(str(Path(__file__).with_name('hub.py')))
    return subprocess.run(command + ['--preview-worker', *args], capture_output=True,
                          creationflags=subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS,
                          timeout=180, check=False)


def render(path, color):
    result = worker(str(path), 'color' if color else 'gray')
    if result.returncode:
        raise RuntimeError('Preview worker failed')
    return models.cached_preview(path, color) or (models.cached_preview(path, False) if color else None)


def prune():
    root = lib.BASE / 'covers/models'
    if not root.is_dir() or root.resolve() != root:
        return
    live = set()
    for game in (0, 1):
        library = lib.SP if game else lib.WU
        if not library.is_dir() or library.resolve() != library:
            return
        for _, _, items in lib.scan(game):
            for path in items:
                for color in (False, True):
                    if game:
                        if lib.spf.manifest(path):
                            continue
                        state = models.silver_cache(path, color)
                        if state:
                            live.update((state[0].name, state[0].with_suffix('.empty').name, state[-1].name))
                            src,toc=state[1:3]
                            live.add(lib.input_record(src,src.stat().st_mtime_ns,toc.stat().st_mtime_ns if toc else 0).name)
                    else:
                        record = models.preview_record(path, color)
                        if record.is_file() and models.cached_preview(path, color):
                            live.add(record.name)
    data = lib.prefs()
    for entry in ('covers', 'previews'):
        live.update(Path(value).name for value in data.get(entry, {}).values() if isinstance(value, str))
    cutoff = time.time() - 7 * 86400
    stale = []
    for path in root.iterdir():
        if not re.fullmatch(r'[0-9a-f]{64}(?:-color)?\.(?:png|empty|json|deps|keys)', path.name):
            continue
        info = path.lstat()
        if info.st_file_attributes & 1024 or info.st_nlink != 1 or not path.is_file():
            continue
        keep = path.name in live or info.st_mtime >= cutoff
        if path.suffix == '.json':
            if info.st_size > 1024:
                continue
            try:
                record = json.loads(path.read_text('utf8'))
                if not re.fullmatch('[a-f0-9]{64}', record['stamp']):
                    continue
                if not re.fullmatch(r'[a-f0-9]{64}(?:-color)?\.png', record['name']):
                    continue
            except (ValueError, KeyError, TypeError):
                continue
            if keep:
                live.add(record['name'])
        elif path.suffix == '.png':
            with path.open('rb') as stream:
                # ModelCover writes a fixed GDI+ RGBA header and color profile.
                if stream.read(62) != bytes.fromhex(
                    '89504e470d0a1a0a0000000d494844520000050000000880080600000067838aef'
                    '000000017352474200aece1ce90000000467414d410000b18f0bfc6105'
                ):
                    continue
        elif path.suffix == '.deps':
            if info.st_size > 16384:
                continue
            try:
                refs = json.loads(path.read_text('utf8'))
                if not isinstance(refs, list) or not all(isinstance(s, str) and s.endswith('.ucas') for s in refs):
                    continue
            except ValueError:
                continue
        elif path.suffix == '.keys':
            try:
                if not lib.read_input(path):
                    continue
            except (TypeError,ValueError):
                continue
        elif info.st_size:
            continue
        if not keep:
            stale.append((path, info))
    for path, info in stale:
        current = path.lstat()
        if (path.name in live or current.st_file_attributes & 1024 or current.st_nlink != 1
                or not os.path.samestat(info, current) or current.st_size != info.st_size
                or current.st_mtime_ns != info.st_mtime_ns):
            continue
        path.unlink()
