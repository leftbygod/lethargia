import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import library
import modelcover as models
import preview_worker


class PreviewCacheTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        home = Path(temp.name).resolve()
        self.root = home / 'covers/models'
        self.root.mkdir(parents=True)
        self.wu = home / 'WuWa'
        self.sp = home / 'SP'
        self.wu.mkdir()
        self.sp.mkdir()
        for module in (library, models):
            context = patch.multiple(module, BASE=home, WU=self.wu, SP=self.sp)
            context.start()
            self.addCleanup(context.stop)

    def test_only_changed_mod_and_shared_materials_invalidate(self):
        first, second = self.wu / 'first', self.wu / 'second'
        for folder in (first, second):
            folder.mkdir()
            (folder / 'mod.ini').write_text('[TextureOverrideComponent0]\nhash=abcdef12')
        image = self.root / ('a' * 64 + '-color.png')
        image.write_bytes(b'\x89PNG\r\n\x1a\npreview')
        with patch.object(models, 'build_wuwa', return_value=image) as render:
            models.build(first, True)
            (second / 'Position.buf').write_bytes(b'changed')
            self.assertEqual(models.cached_preview(first, True), image)
            self.assertEqual(models.build(first, True), image)
            self.assertEqual(render.call_count, 1)
            (second / 'Textures').mkdir()
            (second / 'Textures/Component-0 t=12345678.dds').write_bytes(b'changed')
            self.assertIsNone(models.cached_preview(first, True))
            models.build(first, True)
            (first / 'Position.buf').write_bytes(b'changed')
            self.assertIsNone(models.cached_preview(first, True))

    def test_sp_dependencies_and_cleanup(self):
        group = self.sp / 'group'
        group.mkdir()
        (group / '.lethargia-group').touch()
        mod, other = group / 'mod.pak', group / 'other.pak'
        for path in (mod, other):
            path.touch()
            path.with_suffix('.ucas').write_bytes(bytes(1024))
            path.with_suffix('.utoc').touch()
        record = models.silver_cache(mod, True)[-1]
        library.dump(record, [])
        current = models.silver_cache(mod, True)[0]
        other.with_suffix('.ucas').write_bytes(bytes(2048))
        self.assertEqual(models.silver_cache(mod, True)[0], current)
        library.dump(record, [str(other.with_suffix('.ucas'))])
        self.assertNotEqual(models.silver_cache(mod, True)[0], current)
        library.dump(record, [])
        stale, chosen = (self.root / (key * 64 + '.png') for key in 'bc')
        custom = self.root / 'custom.png'
        for path in (current, stale, chosen, custom):
            path.write_bytes(bytes.fromhex(
                '89504e470d0a1a0a0000000d494844520000050000000880080600000067838aef'
                '000000017352474200aece1ce90000000467414d410000b18f0bfc6105'
            ))
            os.utime(path, (1, 1))
        with patch.object(library, 'prefs', return_value={'covers': {'mod': str(chosen)}}):
            preview_worker.prune()
        self.assertFalse(stale.exists())
        self.assertTrue(all(path.exists() for path in (current, chosen, custom, mod)))
