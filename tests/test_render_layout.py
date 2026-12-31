"""Install and render an original two-material test mesh in a disposable library."""
import json
import re
import struct
import tempfile
import unittest
import zipfile
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch
from PySide6.QtGui import QImage
import importer, library, modelcover


def dds(rgb565):
    head = bytearray(148)
    head[:4] = b'DDS '
    head[84:88] = b'DX10'
    struct.pack_into('<II', head, 12, 256, 256)
    struct.pack_into('<I', head, 128, 72)
    return head + struct.pack('<HHI', rgb565, 0, 0) * (64 * 64)


def pack(path, variant, outside=False, filtered=False):
    root = 'repo/v2/新しい 衣装/'
    cfg = root + 'settings/' if variant else root
    files = (['Data/a.bin', 'Indices/tri.ib', 'other/tex.vb',
              'silk/paint.dds', 'satin/paint.dds'] if variant else
             ['Meshes/Position.buf', 'Meshes/Index.buf', 'Meshes/TexCoord.buf',
              'Textures/One.dds', 'Textures/Two.dds'])
    coords = [(x,0,z) for a,b in [(-30,-1),(1,30)]
              for x,z in [(a,0),(b,0),(b,115),(a,115)]]
    ids = [0,1,2,0,2,3,4,5,6,4,6,7]
    fmt = 'H' if variant else 'I'
    payloads = [b''.join(struct.pack('<fff', *point) for point in coords),
                struct.pack('<12'+fmt,*ids), struct.pack('<ee12x',.5,.5)*8,
                dds(0xcba5), dds(0x3498)]
    with zipfile.ZipFile(path, 'w') as archive:
        resources = ''
        for key, name, data in zip(['xyz','tri','uv','a','b'],files,payloads):
            archive.writestr(root+name, data)
            rel = '../'+name if variant else name
            resources += '[Resource'+key+']\n'
            if key=='tri':
                resources += 'format = DXGI_FORMAT_R'+('16' if variant else '32')+'_UINT\n'
            resources += 'filename = "'+rel+'" ; test\n'
        if outside:
            resources += '[ResourceBad]\nfilename = ../../../../../../out.buf\n'
        commands = '[CommandListBind]\nvb0 = ResourceXYZ\nib = ResourceTri\nvb2 = ResourceUV\n'
        commands += '[TextureOverrideComponent0]\nps-t3 = ref ResourceA\ndrawindexed = 6, 0, 0\n'
        commands += '[TextureOverrideComponent1]\nps-t3 = ref ResourceB\ndrawindexed = 6, 6, 0\n'
        if filtered:
            resources = 'namespace = Mods\\Test\n'+resources
            commands = '[Constants]\nglobal $style = 0\n'+commands
            commands = commands.replace('ps-t3 = ref ResourceA', '''if $style == 1
ps-t[Filter_C0_D_12345678] = ref ResourceB
else
ps-t[Filter_C0_D_12345678] = ref ResourceA
endif
ps-t[Filter_C0_N_12345679] = ref ResourceB''')
            commands = commands.replace('ps-t3 = ref ResourceB', '''ps-t[FilterTextureComponents-1_t_12345678\\Part] = ref Resource\\Mods\\Test\\B
ps-t[FilterTexture3] = ref ResourceA''')
            commands += '''[FilterTextureComponents-1_t_12345678\\Part]
match_format = BC1_UNORM_SRGB
match_dhash = 1234567890123456
[FilterTexture3]
match_format = BC1_UNORM
match_dhash = 1234567890123457
'''
        if variant:
            archive.writestr(cfg+'references.ini',resources)
            resources = ''
        archive.writestr(cfg+'starter.ini',commands+resources)


class LayoutTests(unittest.TestCase):
    def test_viewer_uses_active_draws_and_invalidates_changed_inputs(self):
        import viewer_model
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            archive = root / 'model.zip'
            pack(archive, True, filtered=True)
            with zipfile.ZipFile(archive) as source:
                source.extractall(root / 'mod')
            mod = root / 'mod'
            with patch.object(library, 'WU', root):
                stamp, payload = viewer_model.load(mod)
                size = struct.unpack_from('<I', payload)[0]
                header = json.loads(payload[4:4+size])
                self.assertEqual(header['indices'], 12)
                self.assertEqual([part['component'] for part in header['parts']], ['0', '1'])
                self.assertEqual(len(header['textures']), 2)
                self.assertEqual(viewer_model.load(mod, stamp), (stamp, b''))
                other, low = viewer_model.load(mod, stamp, 1024)
                self.assertNotEqual(other, stamp)
                self.assertTrue(low)
                ini = next(mod.rglob('starter.ini'))
                ini.write_text(ini.read_text().replace('global $style = 0', 'global $style = 1'))
                new_stamp, changed = viewer_model.load(mod, stamp)
                self.assertNotEqual(new_stamp, stamp)
                self.assertNotEqual(changed, payload)
                self.assertEqual(len(json.loads(changed[4:4+struct.unpack_from('<I', changed)[0]])['textures']), 1)

    def test_viewer_switches_and_transparency_are_local(self):
        import viewer_model
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            archive = root / 'model.zip'
            pack(archive, False, filtered=True)
            with zipfile.ZipFile(archive) as source:
                source.extractall(root / 'mod')
            mod = root / 'mod'
            ini = next(mod.rglob('starter.ini'))
            text = ini.read_text().replace('if $style == 1', 'if $style == 2')
            text = text.replace('drawindexed = 6, 6, 0', """
if $style == 0
drawindexed = 6, 6, 0
else if $style == 1
run = CustomShaderFabric
endif
[CustomShaderFabric]
blend = ADD BLEND_FACTOR INV_BLEND_FACTOR
blend_factor[0] = 0.75
blend_factor[1] = 0.75
blend_factor[2] = 0.75
drawindexed = 6, 6, 0
[KeyStyle]
key = P
type = cycle
$style = 0,1,2
""")
            ini.write_text(text)
            original = ini.read_bytes()
            with patch.object(library, 'WU', root):
                def header(state, known=()):
                    stamp, data = viewer_model.load(mod, state=state, known=known)
                    size = struct.unpack_from('<I', data)[0]
                    return stamp, json.loads(data[4:4+size])
                stamp, default = header({})
                self.assertEqual(default['controls'][0]['count'], 3)
                self.assertEqual(default['parts'][1]['opacity'], 1)
                known = [texture['key'] for texture in default['textures']]
                changed, alternative = header({'style': 1}, known)
                self.assertNotEqual(stamp, changed)
                self.assertEqual(alternative['parts'][1]['opacity'], .75)
                self.assertTrue(any(t.get('reuse') for t in alternative['textures']))
                _, hidden = header({'style': 2})
                self.assertEqual(len(hidden['parts']), 1)
                self.assertNotEqual(hidden['textures'][0]['key'], default['textures'][0]['key'])
                self.assertEqual(ini.read_bytes(), original)

    def test_viewer_form_banks_and_mesh_alternatives(self):
        import viewer_model as viewer
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            archive = root / 'model.zip'
            pack(archive, False)
            with zipfile.ZipFile(archive) as source:
                source.extractall(root / 'mod')
            mod = root / 'mod'
            ini = next(mod.rglob('starter.ini'))
            original = ini.read_text()
            with patch.object(library, 'WU', root):
                def header(form, **kwargs):
                    stamp, data = viewer.load(mod, quality=1024, live=True, form=form, **kwargs)
                    size = struct.unpack_from('<I', data)[0]
                    return stamp, json.loads(data[4:4+size])

                self.assertEqual(header(0)[1]['forms'], 1)
                ini.write_text(original.replace('drawindexed = 6, 6, 0',
                                               'if $coat == 1\ndrawindexed = 6, 6, 0\nendif') + """
[Constants]
global $bank = 1
global $coat_f1 = 1
global $coat_f2 = 0
global $color_f1 = 0
global $color_f2 = 1
[CommandListSelect]
if $bank == 2
$coat = $coat_f2
$color = $color_f2
else
$coat = $coat_f1
$color = $color_f1
endif
[KeyCoat1]
key = A
type = cycle
condition = $bank == 1
$coat_f1 = 0,1
[KeyCoat2]
key = A
type = cycle
condition = $bank == 2
$coat_f2 = 0,1
[TextureOverrideColor]
if $color == 1
this = ResourceA
endif
""")
                stamp, first = header(0)
                other, second = header(1, cached=stamp, geometry=first['geometry'])
                self.assertNotEqual(stamp, other)
                self.assertEqual(first['forms'], 2)
                self.assertTrue(second['delta'])
                self.assertEqual([x['key'] for x in first['controls']], ['coat_f1'])
                self.assertEqual([x['key'] for x in second['controls']], ['coat_f2'])
                self.assertEqual(viewer.resident_selection(first, {'coat_f1': 0}), [0])
                self.assertEqual(viewer.resident_selection(second, {}), [0])
                self.assertEqual(header(1, state={'coat_f2': 1})[1]['plan']['active'],
                                 ['0 6', '6 6'])

                # A shared external selector gates two distinct whole bodies.
                for i, folder in enumerate([ini.parent, mod / 'alternate']):
                    if i:
                        with zipfile.ZipFile(archive) as source:
                            source.extractall(folder)
                        folder = next(folder.rglob('starter.ini')).parent
                    text = original.replace('[TextureOverrideComponent0]',
                                            f'[TextureOverrideComponent0]\nhash = abcdef0{i}')
                    text = re.sub(r'(?m)^drawindexed.*$', lambda match:
                                  f'if $\\shared\\mode == {i}\n{match[0]}\nendif', text)
                    (folder / 'starter.ini').write_text(text)
                one, two = header(0)[1], header(1)[1]
                self.assertEqual(one['forms'], 2)
                self.assertNotEqual(one['geometry'], two['geometry'])
                self.assertEqual(len(two['parts']), 2)

    def test_viewer_material_passes_and_aliases(self):
        import viewer_bindings as bindings
        from viewer_forms import Profile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            archive = root / 'model.zip'
            pack(archive, False)
            with zipfile.ZipFile(archive) as source:
                source.extractall(root / 'mod')
            mod = root / 'mod'
            ini = next(mod.rglob('starter.ini'))
            ini.write_text(ini.read_text().replace('ps-t3 = ref ResourceA', """
if ps-t0->format == 98 && ps-t1->format == 77 && ps-t2->format == 61
ps-t0 = ref ResourceN
ps-t1 = ref ResourceL
ps-t2 = ref ResourceMask
ps-t3 = ref ResourceA
elif ps-t0->format == 98 && ps-t1->format == 77 && ps-t2->format == 99
$alternate_pass = 1
ps-t0 = ref ResourceN
ps-t1 = ref ResourceL
ps-t2 = ref ResourceB
ps-t3 = ref ResourceMask
endif
""").replace('ps-t3 = ref ResourceB\ndrawindexed', """
ResourcePalette = ref ResourceA
local $change = ($form == 1 && $color == 0) || ($form == 0 && $color == 1)
if $change
ResourcePalette = ref ResourceB
endif
if ps-t0->HammingDistance(FilterRuntime) == 0
ResourcePalette = ref ResourceMask
endif
ps-t3 = ref ResourcePalette
drawindexed""") + """
[ResourceMask]
filename = Textures/Mask.dds
[ResourceN]
filename = Textures/Mask.dds
[ResourceL]
filename = Textures/Mask.dds
[Present]
if $standard_detected
$form = 0
elif $alternate_detected
$form = 1
endif
""")
            (ini.parent / 'Textures/Mask.dds').write_bytes(dds(0x8410))
            with patch.object(library, 'WU', root):
                options, _, _ = modelcover.wuwa_inputs(mod)
                _, mesh, source = options[0]
                for form, expected in ((0, 'resourcea'), (1, 'resourceb')):
                    values = {'form': form, 'color': 0}
                    slots = {}
                    modelcover.draw_batches(source, values, slots)
                    inputs = bindings.resolve(mod, mesh, source, values, Profile({'form': form}), slots)
                    self.assertEqual(slots['0 6'][1]['diffuse'], expected)
                    self.assertEqual(slots['6 6'][1]['diffuse'], expected)
                    self.assertIn('color', inputs)
                source = source.replace('$alternate_pass', '$unrelated_pass')
                bindings.resolve(mod, mesh, source, values, Profile({'form': 1}), slots)
                self.assertIn('unresolved', slots['0 6'][1])
                self.assertEqual(bindings.referenced_extras(source, mesh, [Path('Other.dds')]), [])

    def test_viewer_hash_forms_require_paired_color_bindings(self):
        import viewer_model as viewer

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            archive = root / 'model.zip'
            pack(archive, False)
            with zipfile.ZipFile(archive) as source:
                source.extractall(root / 'mod')
            mod = root / 'mod'
            ini = next(mod.rglob('starter.ini'))
            layout = """
[Constants]
global $object_guid = 12
[TextureOverrideComponent0]
hash = 12345678
match_first_index = 0
match_index_count = 12
"""
            filters = """
[FilterOne]
match_format = BC7_UNORM_SRGB
match_dhash = 1111111111111111
[FilterTwo]
match_format = BC7_UNORM_SRGB
match_dhash = 2222222222222222
"""
            ini.write_text(ini.read_text().replace('[TextureOverrideComponent0]', layout)
                           .replace('ps-t3 = ref ResourceA', """
ps-t[FilterOne] = ref ResourceA
ps-t[FilterTwo] = ref ResourceB
""") + filters)
            sibling = root / 'evidence'
            sibling.mkdir()
            metadata = sibling / 'mod.ini'
            evidence = layout + """
if ps-t3->HammingDistance(FilterOne) == 0
$variant = 1
elif ps-t3->HammingDistance(FilterTwo) == 0
$variant = 2
endif
""" + filters
            with patch.object(library, 'WU', root):
                def header(form=0, cached=''):
                    stamp, data = viewer.load(mod, cached, quality=1024, live=True, form=form)
                    size = struct.unpack_from('<I', data)[0]
                    return stamp, json.loads(data[4:4+size])
                stamp, original = header()
                self.assertEqual(original['forms'], 1)
                metadata.write_text(evidence.replace('12345678', '87654321'))
                self.assertEqual(header()[1]['forms'], 1)
                metadata.write_text(evidence)
                first, second = header(cached=stamp)[1], header(1)[1]
                self.assertEqual(first['forms'], 2)
                self.assertNotEqual(first['parts'][0]['material'], first['parts'][1]['material'])
                self.assertEqual(second['parts'][0]['material'], second['parts'][1]['material'])
                ini.write_text(ini.read_text().replace(
                    'match_format = BC7_UNORM_SRGB\nmatch_dhash = 222', 'match_format = BC7_UNORM\nmatch_dhash = 222'))
                self.assertEqual(header()[1]['forms'], 1)

    def test_viewer_unscoped_accessory_uses_only_its_reachable_key(self):
        import viewer_model as viewer

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            archive = root / 'model.zip'
            pack(archive, False)
            with zipfile.ZipFile(archive) as source:
                source.extractall(root / 'mod')
            mod = root / 'mod'
            ini = next(mod.rglob('starter.ini'))
            primary = ini.parent
            data = ini.read_text().replace('[TextureOverrideComponent0]', """
[Constants]
global $object_guid = 12
[TextureOverrideComponent0]
hash = 12345678
match_first_index = 0
match_index_count = 6
""").replace('[TextureOverrideComponent1]', """
[TextureOverrideComponent1]
hash = 12345678
match_first_index = 6
match_index_count = 3
[TextureOverrideComponent2]
hash = 12345678
match_first_index = 9
match_index_count = 3
""")
            mod = primary
            ini.write_text(data)
            for name in ('Position.buf', 'TexCoord.buf'):
                buf = mod / 'Meshes' / name
                buf.write_bytes(buf.read_bytes() * 3)
            child = mod / 'detail'
            (child / 'Meshes').mkdir(parents=True)
            (child / 'Textures').mkdir()
            (child / 'Textures/One.dds').write_bytes(dds(0xcba5))
            (child / 'Meshes/Index.buf').write_bytes(struct.pack('<III', 0, 1, 2))
            (child / 'Meshes/TexCoord.buf').write_bytes(struct.pack('<ee12x', .5, .5) * 3)
            pos = child / 'Meshes/Position.buf'
            pos.write_bytes(struct.pack('<9f', -1, 0, 115, -1, 1, 115, -1, 0, 116))
            (child / 'mod.ini').write_text("""
[Constants]
global $object_guid = 3
global persist $part = 1
global persist $unused = 0
[KeyPart]
key = A
type = cycle
$part = 0,1
[KeyUnused]
key = B
type = cycle
$unused = 0,1
[TextureOverrideComponent0]
hash = 23456789
match_first_index = 0
match_index_count = 3
ps-t3 = ref ResourceA
if $part == 1
drawindexed = 3, 0, 0
endif
[ResourceA]
filename = Textures/One.dds
[ResourcePositionBuffer]
filename = Meshes/Position.buf
[ResourceIndexBuffer]
filename = Meshes/Index.buf
[ResourceTexCoordBuffer]
filename = Meshes/TexCoord.buf
""")
            with patch.object(library, 'WU', root):
                def header():
                    _, data = viewer.load(mod, quality=1024, live=True)
                    size = struct.unpack_from('<I', data)[0]
                    return json.loads(data[4:4+size])
                model = header()
                self.assertEqual([x['local'] for x in model['controls']], ['part'])
                self.assertEqual(viewer.resident_selection(model, {}), [0, 6, 12])
                self.assertEqual(viewer.resident_selection(model, {'detail/Meshes:part': 0}), [0, 6])
                pos.write_bytes(struct.pack('<9f', 60, 0, 115, 61, 1, 115, 60, 0, 116))
                self.assertEqual(header()['controls'], [])

    def test_viewer_labels_follow_ini_order_and_visibility(self):
        import viewer_options as options
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            gui = root / 'GUI'
            gui.mkdir()
            (gui / 'texts.txt').write_text("""[parts]
名称 | Necklace | jewel | K | 一,二,三 | Choker, Chain, Hidden | 2
名称 | Veil | veil | V | 一,二 | Shown, Hidden | 1
""", encoding='utf-8')
            metadata = options.parts(root)
            state = [('0',), ('1',), ('2',)]
            def describe(key, states, source=''):
                return options.describe(source, {}, [key], states, key, ('', ''), metadata)
            self.assertEqual(describe('jewel_f1', state)['options'], ['Choker', 'Chain', 'Hidden'])
            self.assertEqual(describe('jewel_f2', state[::-1])['options'], [])
            self.assertEqual(describe('veil_f1', state[:2])['on'], 0)
            source = """[textureoverridecomponent1]
if $cape == 1
drawindexed = 3, 0, 0
endif"""
            self.assertEqual(describe('cape', state[:2], source)['on'], 1)
            self.assertIsNone(describe('color', state[:2])['on'])

    def test_viewer_mixed_atlas_masks_only_decal_ranges(self):
        from PIL import Image, ImageDraw
        from viewer_model import coverage_mask
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'atlas.png'
            atlas = Image.new('RGB', (64, 64), (120, 45, 99))
            draw = ImageDraw.Draw(atlas)
            draw.rectangle((0, 0, 31, 63), fill=(0, 0, 123))
            draw.rectangle((10, 0, 19, 63), fill=(255, 90, 123))
            atlas.save(path)
            uv = [0, 0, .48, 0, 0, .95, .51, 0, .95, 0, .51, .95]
            regions = [dict(start=i, first=i, count=3) for i in (0, 3)]
            mask, flags = coverage_mask(path, atlas.size, regions, uv, list(range(6)), None)
            self.assertEqual(flags, {'0': True, '3': False})
            self.assertEqual(mask[10], 255)
            self.assertEqual(coverage_mask(path, atlas.size, regions, uv, list(range(6)), flags),
                             (None, flags))

    def test_viewer_live_conditions_and_reuse(self):
        import viewer_model as viewer
        import viewer_rules as rules
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            archive = root / 'model.zip'
            pack(archive, False)
            with zipfile.ZipFile(archive) as source:
                source.extractall(root / 'mod')
            mod = root / 'mod'
            ini = next(mod.rglob('starter.ini'))
            text = ini.read_text().replace('drawindexed = 6, 6, 0', """
if $draw_piece
drawindexed = 6, 6, 0
endif
[Constants]
global $managed_slot_id = 2
global $active0
global $choice = 0
global $draw_piece = 1
[CommandListState]
$active0 = 1
$draw_piece = ($choice == 0)
[KeyChoice]
key = P
condition = ($active0 == 1) && $managed_slot_id == 2
type = cycle
$choice = 0,1
[KeyHelp]
key = H
type = toggle
$help = 1
""")
            ini.write_text(text)
            with patch.object(library, 'WU', root):
                stamp, data = viewer.load(mod, live=True)
                size = struct.unpack_from('<I', data)[0]
                header = json.loads(data[4:4+size])
                self.assertEqual([x['key'] for x in header['controls']], ['choice'])
                self.assertEqual(viewer.resident_selection(header, {'choice': 1}), [0])
                self.assertEqual(viewer.resident_selection(header, {'choice': 0}), [0, 6])
                known = {x['key']: x['regions'] for x in header['textures']}
                changed, delta = viewer.load(mod, state={'choice': 1}, live=True,
                                             known=known, geometry=header['geometry'])
                self.assertNotEqual(stamp, changed)
                new = json.loads(delta[4:4+struct.unpack_from('<I', delta)[0]])
                self.assertTrue(new['delta'])
                self.assertLess(len(delta), len(data))
                self.assertEqual(ini.read_text(), text)
                self.assertFalse(rules.guard('$managed_slot_id == 1', {'managed_slot_id': 2}, ''))
                self.assertFalse(rules.guard('$active1 == 1', {'active0': 1}, ''))

    def test_viewer_derived_values_are_declarative(self):
        import viewer_rules as rules
        source = """[CommandListState]
if $style == 1
$flag = 1
else
$flag = 0
endif
$draw_piece = ($flag == 1)
[TextureOverrideComponent0]
if $draw_piece
drawindexed = 3, 0, 0
endif
"""
        direct, used = rules.dependencies(source)
        self.assertIn('style', used)
        self.assertNotIn('style', direct)
        self.assertEqual(rules.variables(source, {'style': 0}, used)['draw_piece'], 0)
        self.assertEqual(rules.variables(source, {'style': 1}, used)['draw_piece'], 1)

    def test_viewer_switch_hit_area(self):
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtWidgets import QApplication
        from PySide6.QtTest import QTest
        from viewer import Switch
        app = QApplication.instance() or QApplication([])
        field = Switch()
        field.show()
        for x, expected in ((8, True), (29, False), (8, True), (29, False)):
            QTest.mouseClick(field, Qt.LeftButton, Qt.NoModifier, QPoint(x, 12))
            self.assertEqual(field.isChecked(), expected)
        QTest.keyClick(field, Qt.Key_Space)
        self.assertTrue(field.isChecked())
        field.close()

    def test_viewer_shared_iris_uv_and_paired_atlas(self):
        from PIL import Image, ImageDraw
        from viewer_model import pack
        import math
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            positions, texcoords, indices = [], [], []
            for side in (-1, 1):
                start = len(positions)
                for i in range(12):
                    angle = i * math.pi / 6
                    x, y = math.cos(angle), math.sin(angle)
                    positions.append(struct.pack('<fff', side*3+x, 0, 130+y))
                    texcoords.append(struct.pack('<8e', .5+.44*x, .5+.44*y, 0, 0,
                                                 .5+.25*side+.2*x, .5+.2*y, 0, 0))
                for i in range(1, 11):
                    indices.extend((start, start+i, start+i+1))
            indices.extend((0, 1, 2))
            (root/'Position.buf').write_bytes(b''.join(positions))
            (root/'TexCoord.buf').write_bytes(b''.join(texcoords))
            (root/'Index.buf').write_bytes(struct.pack('<63I', *indices))
            (root/'eye.dds').touch()  # The texture cache reads metadata even with mocked decoders.
            image = Image.new('RGB', (64, 64))
            draw = ImageDraw.Draw(image)
            draw.ellipse((4, 10, 59, 54), fill='white')
            def render():
                with patch.object(modelcover, 'decode_map', return_value=image.tobytes()), \
                     patch('viewer_model.read_pixels', return_value=bytes(64*64*4)):
                    data = pack(root, '0 60 1\n60 3 0', {}, {1: (root/'eye.dds', (64,64,7), 'eye')},
                                True, 1024, {}, {}, [], False, {}, 'rev')
                length = struct.unpack_from('<I', data)[0]
                header = json.loads(data[4:4+length])
                offset = 4 + (length+3)//4*4
                offset += header['vertices']*12
                uv = struct.unpack_from('<2f', data, offset)
                selected = struct.unpack_from('<63I', data, offset+header['vertices']*8)
                return header, uv, selected
            shared, original, indices_before = render()
            self.assertEqual(shared['vertices'], 24)
            self.assertEqual(indices_before, tuple(indices))
            image.paste('black', (0, 0, 64, 64))
            draw.ellipse((3, 16, 29, 48), fill='white')
            draw.ellipse((35, 16, 61, 48), fill='white')
            paired, uv, changed = render()
            self.assertEqual(original, uv)
            self.assertEqual(changed[-3:], (0, 1, 2))
            self.assertGreaterEqual(changed[0], 24)
            self.assertNotEqual(paired['geometry'], shared['geometry'])

    def test_viewer_mip_and_budget(self):
        import viewer_model as viewer
        self.assertEqual(viewer.image_size(2048, 512, 1024), (1024, 256))
        self.assertEqual(viewer.image_size(256, 128, 4096), (256, 128))
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / 'atlas.dds'
            header = dds(0)[:148]
            struct.pack_into('<II', header, 12, 256, 512)
            struct.pack_into('<I', header, 28, 2)
            red = struct.pack('<HHI', 0xf800, 0, 0)
            green = struct.pack('<HHI', 0x07e0, 0, 0)
            file.write_bytes(header + red * (128 * 64) + green * (64 * 32))
            pixels = viewer.read_pixels(file, (512, 256, 1), (256, 128))
            self.assertEqual(pixels[:4], bytes((0, 255, 0, 255)))
            self.assertEqual(len(pixels), 256 * 128 * 4)
        materials = {i: (None, (4096, 4096, 7), 'eye' if i == 1 else None) for i in range(1, 21)}
        draws = [dict(material=i, count=i * 3) for i in materials]
        sizes = viewer.texture_sizes(materials, draws, 4096, 10 * 1024**2)
        self.assertEqual(sizes[1], (4096, 4096))
        self.assertLessEqual(sum(w * h * 4 for w, h in sizes.values()), 144 * 1024**2)
        self.assertTrue(all(w >= 1024 for w, _ in sizes.values()))

    def test_texture_variant_order(self):
        body = """[textureoverridecostume]
if $variant == 1
this = resourcefirst
else
this = ref resourcesecond
endif"""
        chosen = set()
        modelcover.batches(body, {'variant':0}, active_refs=chosen)
        self.assertEqual(chosen, {'resourcesecond'})
        self.assertEqual(modelcover.material_hint(Path('01.dds'), ['resourcetexturecomponents-3_t_a0123456']), 'components-3 t=a0123456')

    def test_switch_during_render_and_empty_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            mod = home / 'mods' / 'character' / 'outfit'
            mod.mkdir(parents=True)
            (mod / 'mod.ini').write_text('[Constants]')
            disabled = mod.with_name('DISABLED_outfit')
            with patch.multiple(modelcover, BASE=home, WU=home / 'mods'):
                calls = []
                def render(path, color, stamp):
                    calls.append(path)
                    if path == mod:
                        mod.rename(disabled)
                        return None
                    image = home / 'covers' / 'models' / ('a' * 64 + '-color.png')
                    image.parent.mkdir(parents=True, exist_ok=True)
                    image.write_bytes(b'\x89PNG\r\n\x1a\npreview')
                    return image
                with patch.object(modelcover, 'build_wuwa', side_effect=render):
                    image = modelcover.build(mod, True)
                    self.assertEqual(calls, [mod, disabled])
                    record = next(image.parent.glob('*.json'))
                    cache = json.loads(record.read_text())
                    self.assertEqual(cache['name'], image.name)
                    cache['name'] = ''
                    record.write_text(json.dumps(cache))
                    self.assertEqual(modelcover.build(disabled, True), image)
                    self.assertEqual(calls, [mod, disabled, disabled])
                    self.assertEqual(modelcover.build(disabled, True), image)
                    self.assertEqual(len(calls), 3)
                with patch.object(modelcover, 'build_wuwa', return_value=None):
                    self.assertIsNone(modelcover.build(disabled, False))
                    self.assertEqual(list(image.parent.glob('*.json')), [record])

    def test_silver_menu_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            mod = home / 'outfit' / 'outfit.pak.disabled'
            mod.parent.mkdir()
            mod.touch()
            with patch.object(library, 'SP', home):
                for key in ('[', ']', 'F7', '/'):
                    (mod.parent / 'README.txt').write_text(f'Press {key} to open or close the menu.')
                    self.assertEqual([row[:2] for row in library.silver_keys(mod)], [(0, key)])

    def test_silver_alternative_menu_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            mod = root / 'outfit' / 'outfit.pak'
            mod.parent.mkdir()
            mod.touch()
            with patch.object(library, 'SP', root):
                readme = mod.parent / 'README.txt'
                readme.write_text('Press F7 (or \x60) to open the menu.\nF8: Hide hat')
                self.assertEqual([row[:2] for row in library.silver_keys(mod)],
                                 [(0, 'F7'), (0, '\x60'), (2, 'F8')])
                readme.write_text('Press F4 or F5 to toggle the panel.')
                self.assertEqual([row[:2] for row in library.silver_keys(mod)],
                                 [(0, 'F4'), (0, 'F5')])

    def test_silver_large_toc_with_shared_blocks(self):
        block = 16384
        header = b'/T_Test_Skin01_A_D\0' + struct.pack('<4I', 128, 128, 1, 8)
        header += b'PF_DXT5\0' + bytes(12)
        texture = (header + bytes(block)).ljust(block * 2, b'\0')
        mesh = b'SkeletalMesh'.ljust(block, b'\0')
        data = mesh + texture + mesh + bytes(block)
        # Two variants share the same second block. The texture is a separate export.
        positions = [0, block * 4, block * 3, block * 4, block, block * 2]
        count = 700000
        toc = bytearray(144)
        toc[:16] = b'-==--==--==--==-'
        struct.pack_into('<7I', toc, 20, 144, 3, count, 12, 0, 32, block)
        for key in (b'mesh0001', b'mesh0002', b'texture1'):
            toc.extend(key + b'\0\0\0\1')
        for i in range(3):
            toc.extend((i * block * 2).to_bytes(5, 'big') + (block * 2).to_bytes(5, 'big'))
        for pos in positions:
            toc.extend(pos.to_bytes(5, 'little') + block.to_bytes(3, 'little') * 2 + b'\0')
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'test.utoc'
            with path.open('wb') as stream:
                stream.write(toc)
                stream.truncate(144 + 3 * 22 + count * 12)
            with modelcover.silver_data(path, data) as (view, chunks):
                self.assertEqual(len(chunks), 2)
                self.assertEqual(len(view), block * 4)
                colors, _ = modelcover.silver_textures(view, chunks)
                self.assertEqual(colors[b't_test_skin01_a_d'][1:], (3, 128, 128))
            with path.open('r+b') as stream:
                stream.seek(80)
                stream.write(b'\2')
            self.assertEqual(modelcover.silver_chunks(path, data), {})

    def test_silver_held_menu_keys(self):
        names = [b'IsInputKeyDown', b'PanelShown', b'OnButtonClickedEvent', b'F4', b'Slash', b'F1']
        header = struct.pack('<IIQ', len(names), sum(map(len, names)), 0xc1640000)
        header += bytes(8 * len(names)) + b''.join(struct.pack('>H', len(n)) for n in names)
        data = header + b''.join(names)
        for index in (3, 4):
            data += b'\x1c....\x2f....\x20\0\0\0\x21' + struct.pack('<II', index, 0) + b'\x30\x16'
        with tempfile.TemporaryDirectory() as tmp:
            mod = Path(tmp).resolve() / 'outfit.pak.disabled'
            mod.touch()
            mod.with_name('outfit.ucas').write_bytes(data)
            with patch.object(library, 'SP', mod.parent):
                self.assertEqual([row[:2] for row in library.silver_keys(mod)], [(0, 'F4'), (0, '/')])

    def test_silver_large_mesh_and_streamed_color(self):
        vertices = 725082
        data = b'\x04\x04\0\0\0' + struct.pack('<I', 300) + bytes(1200)
        data += struct.pack('<4I', 12, vertices, 12, vertices) + bytes(12 * vertices)
        self.assertEqual(next(modelcover.silver_meshes(data))[0], vertices)
        header = b'/T_Test_Skin01_A_D\0' + struct.pack('<4I', 2048, 2048, 1, 8)
        header += b'PF_DXT5\0' + struct.pack('<5I', 1, 11, 0, 1024, 1024)
        chunks = {(b'key', 1): (0, len(header)), (b'key', 2): (len(header), 1024**2)}
        textures, _ = modelcover.silver_textures(header + bytes(1024**2), chunks)
        self.assertEqual(textures[b't_test_skin01_a_d'], (len(header), 3, 1024, 1024))

    def test_silver_alternative_outfits(self):
        names = [b'SetMaterial', b'OnButtonClickedEvent', b'Cloth']
        data = struct.pack('<IIQ', len(names), sum(map(len, names)), 0xc1640000)
        data += bytes(8 * len(names)) + b''.join(struct.pack('>H', len(n)) for n in names)
        data += b''.join(names)
        def assign(slot):
            return b'\x1b' + bytes(8) + b'\x1d' + struct.pack('<I', slot) + b'\x01' + struct.pack('<II', 1, 2)
        data += assign(0) + assign(1) + bytes(300) + assign(0) + assign(2)
        chunks = {(b'widget', 1): (0, len(data))}
        sections = [(0, 0, 30), (1, 30, 30), (2, 60, 30)]
        self.assertEqual(modelcover.silver_outfit(data, chunks, sections), {0, 1})
        self.assertIsNone(modelcover.silver_outfit(data, chunks, sections + [(3, 90, 30)]))

    def test_spf_import_and_toggle(self):
        manifest = """[Mod]
format=1
id=test
name=Demo
[TargetBody]
meshes=
    /Game/Characters/SK_Demo_Body01,
    /Game/Characters/SK_Demo_Body02
[ToggleGroupCoat]
key=NumPad3
modifier=Alt
label=Coat
default=1
state.0.label=On
state.1.label=Off
state.1.hide=2, 4
[ParameterWidth]
public=true
variable=$width
label=Width
min=0
max=1
[KeyWidth]
key=Ctrl+F8
trigger=cycle
$width=0, 1
[ActionUnsafe]
code=
    [KeyFake]
    key=F2
[ParameterPrivate]
public=false
label=Hidden
"""
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            root = home / 'SP'
            root.mkdir()
            archive = home / 'test.zip'
            with zipfile.ZipFile(archive, 'w') as z:
                z.writestr('folder/model.pak', b'')
                z.writestr('folder/mod.ini', manifest)
                z.writestr('folder/ignored.ini', '[KeyFake]\nkey=F1')
                z.writestr('folder/script.py', 'raise AssertionError()')
            with patch.multiple(library, SP=root, BASE=home), patch.multiple(importer, SP=root, BASE=home):
                folder = importer.install(archive, root, 'Sample', 1)
                package, = library.silver_packages(folder)
                config = package.with_name('mod.ini.disabled')
                self.assertEqual(config.read_text(), manifest)
                self.assertFalse((package.parent / 'script.py').exists())
                self.assertFalse((package.parent / 'ignored.ini').exists())
                self.assertEqual(library.spf.preview_targets(config),
                                 ({b'sk_demo_body01', b'sk_demo_body02'}, {2, 4}))
                keys = library.info(package)[1]
                self.assertEqual([row[1] for row in keys if row[0] == 2], ['Alt + Num 3', 'Ctrl + F8'])
                self.assertIn('On / Off', keys[0][2])
                self.assertEqual(len(keys), 3)
                enabled = library.switch(package)
                self.assertTrue(enabled.is_file())
                self.assertTrue((enabled.parent / 'mod.ini').is_file())
                with patch.object(library, 'running', return_value=False):
                    self.assertEqual(library.undo(), package)
                self.assertTrue(config.is_file())

    def test_spf_flat_and_ambiguous_packages(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            folder = root / 'outfits'
            folder.mkdir()
            a, b = folder / 'a.pak', folder / 'b.pak'
            a.touch()
            b.touch()
            shared, flat = folder / 'mod.ini', folder / 'a.spf.ini'
            shared.write_text('[Mod]\nid=common\n[KeyMenu]\nkey=F4')
            flat.write_text('[Mod]\nid=one\n[ToggleGroupItem]\nkey=Shift+Slash\nlabel=Item')
            with patch.object(library, 'SP', root):
                self.assertEqual(library.silver_packages(root), [a, b, shared])
                self.assertEqual(library.spf_config(a), flat)
                self.assertIsNone(library.spf_config(b))
                self.assertEqual(library.info(a)[1][0][1], 'Shift + /')
                self.assertEqual(library.info(shared)[1][0][1], 'F4')

    def test_silver_mesh_roles(self):
        data = bytearray(4096)
        for offset, part in [(0, b'Hair01'), (1024, b'Body01'), (2048, b'Face01')]:
            header = b'/Game/Characters/SK_Test_' + part + b'/Game/Characters/SK_Test_Skeleton'
            data[offset:offset+len(header)] = header
        chunks = {(bytes([i]), 1): (i * 1024, 1024) for i in range(3)}
        parts = modelcover.silver_parts(data, chunks)
        self.assertEqual([v[0] for v in parts.values()], [b'hair', b'body', b'face'])
        self.assertEqual({v[1] for v in parts.values()}, {b'sk_test_skeleton'})

    def test_internal_only(self):
        index = {Path('a.buf'): 'inside'}
        self.assertEqual(modelcover.asset_lookup(index,Path('meta'),'../a.buf'),'inside')
        for value in ('../../a.buf',r'C:\a.buf',r'\\server\share\a.buf','a.buf:stream'):
            self.assertIsNone(modelcover.asset_lookup(index,Path('meta'),value))

    def test_install_variants(self):
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            home = Path(tmp).resolve()
            wu = home/'mods'
            wu.mkdir()
            for module in (importer,library,modelcover):
                stack.enter_context(patch.multiple(module, BASE=home, WU=wu))
            renders=[]
            for variant, filtered in [(False,False),(True,False),(True,True)]:
                archive=home/'export.zip'
                pack(archive,variant,filtered=filtered)
                mod=importer.install(archive,wu,'my test '+str(len(renders)),0)
                self.assertIn(mod,[p for name,d,mods in library.scan() for p in mods])
                color=modelcover.build(mod,True)
                gray=modelcover.build(mod)
                self.assertTrue(color and gray)
                self.assertEqual(color,modelcover.build(mod,True))
                renders.append((color.read_bytes(),gray.read_bytes()))
                if not variant:
                    ini = next(mod.rglob('starter.ini'))
                    data = ini.read_text(encoding='utf8')
                    data = data.replace('ps-t3 = ref ResourceA', r"""ps-t3 = ref ResourceB
ps-t[Filter_C0_D_12345678] = ref ResourceB
ps-t3 = ref ResourceA""")
                    data = data.replace('ps-t3 = ref ResourceB\ndrawindexed', r"""ps-t3 = ref ResourceA
Resource\RabbitFX\Diffuse = ref ResourceB
drawindexed""")
                    ini.write_text(data, encoding='utf8')
                    self.assertEqual(modelcover.build(mod, True).read_bytes(), renders[0][0])
                img=QImage(str(color))
                self.assertGreater(img.pixelColor(300,1000).blue(),img.pixelColor(300,1000).red())
                self.assertGreater(img.pixelColor(950,1000).red(),img.pixelColor(950,1000).blue())
            self.assertEqual(renders[0],renders[1])
            self.assertEqual(renders[0],renders[2])
            pack(archive,True,True)
            with self.assertRaises(ValueError):
                importer.install(archive,wu,'outside',0)


if __name__=='__main__':
    unittest.main()
