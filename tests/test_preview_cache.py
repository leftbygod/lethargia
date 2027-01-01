import os
import struct
import subprocess
import compare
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

    def test_spf_parent_collision(self):
        folder = self.sp / 'sample'
        (folder / 'sub').mkdir(parents=True)
        (folder / '.lethargia-mod').touch()
        direct, nested = folder / 'a.pak', folder / 'sub/a.pak'
        config = folder / 'a.spf.ini'
        config.write_text('[Mod]\nid=demo')
        direct.touch()
        nested.touch()
        self.assertEqual(library.spf_config(direct), config)
        self.assertIsNone(library.spf_config(nested))
        self.assertEqual(library.silver_moves(nested, False), [(nested, nested.with_name('a.pak.disabled'))])
        direct.rename(folder / 'other.pak')
        self.assertEqual(library.spf_config(nested), config)

    def test_only_competing_surface_cache_is_rebuilt(self):
        mod = self.wu / 'model'
        mod.mkdir()
        ini = mod / 'mod.ini'
        image = self.root / ('c' * 64 + '-color.png')
        image.write_bytes(b'\x89PNG\r\n\x1a\npreview')
        for commands, expected in [('ps-t3 = ResourceColor', image),
                                   ('ps-t3 = ResourceColor\nps-t[FilterOther] = ResourceMap', None)]:
            ini.write_text('[TextureOverrideComponent0]\n' + commands + '\ndrawindexed = 3, 0, 0')
            stamp = models.preview_stamp(mod, True)
            library.dump(models.preview_record(mod, True), dict(stamp=stamp, name=image.name, schema=4))
            self.assertEqual(models.cached_preview(mod, True), expected)
            self.assertTrue(image.is_file())

    def test_wuwa_retry_and_geometry(self):
        mod = self.wu / 'sample'
        mod.mkdir()
        gray = self.root / ('a' * 64 + '.png')
        color = self.root / ('b' * 64 + '-color.png')
        for image in (gray, color):
            image.write_bytes(b'\x89PNG\r\n\x1a\npreview')
        with patch.object(models, 'build', side_effect=[OSError(), gray]):
            self.assertEqual(compare.previews_for_card(mod, True), [gray])
        record = models.preview_record(mod, True)
        library.dump(record, dict(stamp=models.preview_stamp(mod, True), name=gray.name, schema=2))
        self.assertIsNone(models.cached_preview(mod, True))
        with patch.object(models, 'build_wuwa', return_value=color):
            for ext in ('.ib', '.vb', '.buffer', '.raw', '.dat'):
                models.build(mod, True)
                self.assertEqual(models.cached_preview(mod, True), color)
                (mod / ('mesh' + ext)).write_bytes(b'new')
                self.assertIsNone(models.cached_preview(mod, True))

    def test_sp_retry_after_renderer_failure(self):
        mod = self.sp / 'sample.pak'
        mod.touch()
        mod.with_suffix('.utoc').touch()
        data = bytearray(1024)
        struct.pack_into('<3H', data, 0, 0, 1, 2)
        struct.pack_into('<9f', data, 22, 0, 0, 0, 0, 0, 120, 0, 0, 110)
        mod.with_suffix('.ucas').write_bytes(data)
        dest = models.silver_cache(mod, True)[0]
        dest.with_suffix('.empty').touch()
        outcomes = [subprocess.CompletedProcess([], 1, b''),
                    subprocess.CompletedProcess([], 0, b'\x89PNGsuccess')]
        with (patch.object(models, 'silver_meshes', return_value=[(3, 0, 6, 2, 3)]),
              patch.object(models, 'silver_parts', return_value={0: (b'body', None, b'mesh', 1024)}),
              patch.object(models, 'silver_inputs', return_value='0 3 1'),
              patch.object(subprocess, 'run', side_effect=outcomes)):
            self.assertIsNone(models.silver_build(mod, True))
            self.assertEqual(models.silver_build(mod, True), dest)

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
