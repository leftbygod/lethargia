import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import library


class LibraryLayout(unittest.TestCase):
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
