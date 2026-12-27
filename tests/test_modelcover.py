"""WuWa preview regressions, without game files, launchers or UI."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import modelcover as m


class PreviewTests(unittest.TestCase):
    def test_grouped_variants(self):
        condition = '$coat == 0 && ($style == 1 || $style == 2)'
        self.assertFalse(m.enabled(condition, dict(coat=1, style=2)))
        self.assertTrue(m.enabled(condition, dict(coat=0, style=2)))

    def test_per_form_material_pass(self):
        code = """[commandlistapplyformstate]
$choice = $choice_f1
[textureoverridecomponent3]
ps-t3 = ref resourcejewel_d
drawindexed = 3, 0, 0
if $choice == 1
ps-t0 = ref resourcebody_d
drawindexed = 6, 3, 0
endif"""
        slots = {}
        m.batches(code, dict(form=1, choice=0, choice_f1=1), slots)
        self.assertEqual(slots['0 3'][1]['3'], 'resourcejewel_d')
        self.assertEqual(slots['3 6'][1]['3'], 'resourcebody_d')

    def test_head_fallback(self):
        for role in ('eye', 'face'):
            material = m.neutral_material(role)
            self.assertEqual(len(material), 128 * 128 * 4)
            self.assertEqual(set(material[3::4]), {255})
            self.assertGreater(len(set(material[1::4])), 10)

    def test_shared_iris(self):
        image = bytearray([20, 10, 30]) * 4096
        self.assertNotEqual(m.classify_map(image), 'iris')
        for y in range(60, 64):
            for x in (*range(4), *range(60, 64)):
                offset = 3 * (y * 64 + x)
                image[offset:offset+3] = bytes([219, 211, 206])
        self.assertEqual(m.classify_map(image), 'iris')

    def test_character_matching(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            main = root / 'custom' / 'Outfit'
            main.mkdir(parents=True)
            ini = '[textureoverridecomponent0]' + '\nhash = '
            for name, key in [('another', '01234567'), ('wrong', '00000000')]:
                base = main.parent / name
                (base / 'Textures').mkdir(parents=True)
                (base / 'mod.ini').write_text(ini + key)
                (base / 'Textures' / 'Components-2 t=aaaaaaaa.dds').touch()
                (base / 'Textures' / 'Components-3 t=bbbbbbbb.dds').touch()
            with patch.object(m, 'WU', root):
                matches = m.local_materials(main, [(1, main, ini + '01234567')])
            self.assertEqual(matches, {'01234567': [
                main.parent / 'another' / 'Textures' / 'Components-2 t=aaaaaaaa.dds']})


if __name__ == '__main__':
    unittest.main()
