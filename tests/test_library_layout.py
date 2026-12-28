import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import library
import setup_ui


class LibraryLayout(unittest.TestCase):
    def test_detect_portable_xxmi_in_another_installation(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            hub = base / 'My portable hub'
            xxmi = hub / 'Engines/XXMI'
            aurora = hub / 'Engines/Aurora/Aurora.exe'
            for path in (hub / 'Lethargia.exe', hub / 'version.txt', aurora,
                         xxmi / library.LOADER_EXES[0], xxmi / 'WWMI/d3d11.dll',
                         xxmi / 'WWMI/Core/WWMI/WuWa-Model-Importer.ini'):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            (xxmi / 'WWMI/Mods').mkdir()
            library.dump(xxmi / library.XX_CONFIG, {'Importers': {'WWMI': {'Importer': {}}}})
            cfg = base / 'aurora.json'
            library.dump(cfg, {'app_location': str(aurora)})
            with patch.multiple(setup_ui, CFG=cfg, SANDBOX=True, BASE=base / 'fresh'), \
                    patch.object(library, 'XX', base / 'fresh/Engines/XXMI'):
                self.assertEqual(setup_ui.detect_loader(0, {}), xxmi)
                self.assertEqual(setup_ui.detect_loader(1, {}), aurora.parent)
                self.assertEqual(list(setup_ui.nearby_engines(base)), [hub / 'Engines'])
                self.assertEqual(setup_ui.detect_loader(0, {'xxmiPath': str(xxmi)}), xxmi)

    def test_external_mixed_library(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / 'Мои моды'
            def add(name):
                mod = root / name
                mod.mkdir(parents=True)
                (mod / 'mod.ini').write_text('[Constants]')
                return mod

            loose = add('Standalone')
            add('Standalone/Assets/Config')
            expected = {root: [loose]}
            for i in range(100):
                group = f'Персонаж {i}'
                expected[root / group] = [add(group + '/A'), add(group + '/DISABLED_B')]
            nested = add('Collection/Alt form/Skin')
            expected[nested.parent] = [nested]
            with patch.object(library, 'WU', root):
                result = library.scan()
                self.assertEqual(len(result), len(expected))
                self.assertEqual({d: mods for _, d, mods in result}, expected)


if __name__ == '__main__':
    unittest.main()
