import contextlib
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import library
import viewer_model
import viewer_rules
import modelcover
from test_render_layout import pack
from wuwa import ini, evaluate


class SceneTests(unittest.TestCase):
    def test_relocated_color_requires_a_matching_active_bundle(self):
        from wuwa.materials import relocated_color
        from test_render_layout import dds
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            refs = {}
            for name in ('red', 'blue', 'vector', 'params'):
                data = dds(0xcba5)
                if name in ('vector', 'params'):
                    struct.pack_into('<I', data, 128, 71)
                refs[name] = root / (name + '.dds')
                refs[name].write_bytes(data)
            layout = {'3': {'red', 'blue'}, '0': {'vector'}, '2': {'params'}}
            slots = {'12': 'vector', '14': 'params', '6': 'blue'}
            self.assertEqual(relocated_color(layout, slots, refs, root), refs['blue'])
            self.assertIsNone(relocated_color(layout, {'6': 'blue'}, refs, root))
            slots['7'] = 'red'
            self.assertIsNone(relocated_color(layout, slots, refs, root))
            del slots['6']
            self.assertEqual(relocated_color(layout, slots, refs, root), refs['red'])

    def test_uv_proof_preserves_winding_and_triangle_multiplicity(self):
        from viewer_bindings import uv_triangles
        a,b,c = b'aaaa', b'bbbb', b'cccc'
        target = uv_triangles(a+b+c)
        self.assertEqual(target, uv_triangles(c+a+b))
        self.assertNotEqual(target, uv_triangles(b+a+c))
        self.assertFalse(uv_triangles((a+b+c)*2) <= target)
        self.assertFalse(uv_triangles(a+b))

    def test_split_ranges_require_complete_native_interval(self):
        from viewer_bindings import whole_draw
        self.assertEqual(whole_draw(['9 6', '3 6'], ('3','12')), '3 12')
        self.assertIsNone(whole_draw(['3 3', '9 6'], ('3','12')))
        self.assertIsNone(whole_draw(['3 9', '9 6'], ('3','12')))
        self.assertIsNone(whole_draw(['3 6', '9 6'], ('0','12')))

    def test_atlas_scope_follows_active_filter_pair(self):
        from wuwa.materials import component_maps
        from types import SimpleNamespace
        from test_render_layout import dds
        text = """
[TextureOverrideComponent12]
run = CommandListApply
drawindexed = 6, 0, 0
[TextureOverrideComponent31]
drawindexed = 6, 6, 0
[CommandListApply]
ps-t[FilterPaint] = ResourcePaint
run = snapshotinitialtextures
if $enabled
    ps-t[FilterChannel] = ResourceChannel
endif
if $restore
    run = restoreinitialtextures
endif
[FilterPaint]
match_format = BC7_UNORM_SRGB
match_dhash = 1212121212121212
[FilterChannel]
match_format = R8_UNORM
match_dhash = 3434343434343434
[ResourcePaint]
filename = Textures/Components-12-31 t=12121212.dds
[ResourceChannel]
filename = Textures/Components-12-31 t=34343434.dds
"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / 'Textures').mkdir()
            refs = {s.name: root / s.fields['filename'] for s in ini.own(text)
                    if 'filename' in s.fields}
            for p in refs.values():
                p.write_bytes(dds(0x3498))
            mesh = SimpleNamespace(parent=root, refs=refs, images=list(refs.values()))
            for enabled, restore, expected in [(0,0,False), (1,0,True), (1,1,False)]:
                result = evaluate.Evaluation(text, {'enabled':enabled, 'restore':restore}).run()
                slots = {}
                evaluate.project(result, slots)
                self.assertEqual(slots['0 6'][1], {'filterpaint':'resourcepaint'})
                self.assertEqual(slots['6 6'][1], {})
                maps, _, _ = component_maps(text, mesh, result.refs, slots, None, result)
                self.assertIn(refs['resourcepaint'], maps['12'])
                self.assertEqual(refs['resourcepaint'] in maps.get('31', {}), expected)
                hidden, _, _ = component_maps(text, mesh, result.refs, slots, {'6 6'}, result)
                self.assertNotIn('31', hidden)

    def test_companion_override_uses_declaring_file(self):
        from types import SimpleNamespace
        from wuwa.scene import companion_names
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            refs = {'resourcepaint': root / 'a.dds', 'resourceother': root / 'b.dds'}
            mesh = SimpleNamespace(images=[*refs.values(), root / 'c.dds'], refs=refs)
            for filename, expected in [('b.dds', 'resourceother'), ('c.dds', 'companion:c.dds'),
                                       ('missing.dds', 'unresolved:resourcepaint')]:
                _, source = ini.link([(root / 'extra.ini', f"""
[ResourcePaint]
filename = {filename}
[TextureOverridePaint]
hash = 12345678
this = ResourcePaint
""")])[0]
                result = evaluate.Evaluation(source, {}).run()
                aliases = companion_names(root, mesh, source, result)
                self.assertEqual(aliases['resourcepaint'], expected)
                if filename != 'missing.dds':
                    self.assertEqual(mesh.refs[expected], root / filename)
                self.assertEqual(mesh.refs['resourcepaint'], root / 'a.dds')

    def test_lookup_provenance_expires_on_rebind(self):
        bindings = {'diffuse': 'other', 'lookup': 'other'}
        evaluate.bind(bindings, 'diffuse', 'local')
        self.assertEqual(bindings, {'diffuse': 'local'})

    def test_active_surface_alias_wins_over_other_native_filter(self):
        from wuwa.scene import scenes
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            pack(root / 'mod.zip', False)
            with zipfile.ZipFile(root / 'mod.zip') as archive:
                archive.extractall(root / 'mod')
            mod = root / 'mod'
            source = next(mod.rglob('starter.ini'))
            source.write_text(source.read_text().replace('ps-t3 = ref ResourceA', """
run = CommandListSurface
ps-t[FilterOther] = ref ResourceB
""") + """
[Constants]
global $paint = 0
[KeyPaint]
key = P
type = cycle
$paint = 0,1
[CommandListSurface]
local $main = ps-t0->format == 98 && ps-t3->format == 99
if $main
    run = CommandListPalette
    ps-t3 = ref ResourceSelected
endif
[CommandListPalette]
if $paint
    ResourceSelected = ref ResourceB
else
    ResourceSelected = ref ResourceA
endif
[FilterOther]
match_format = BC7_UNORM_SRGB
match_dhash = 1234567890123456
""")
            with patch.object(library, 'WU', root):
                for live in (False, True):
                    for paint, expected in enumerate(('One.dds', 'Two.dds')):
                        with contextlib.closing(scenes(mod, live=live, state={'paint': paint})) as models:
                            scene = next(models)
                            material = int(scene.commands.splitlines()[0].split()[2])
                            self.assertEqual(scene.materials[material][0].name, expected)
                            self.assertEqual(scene.issues, {})

    def test_scoped_dhash_and_active_this(self):
        from wuwa.materials import apply_overrides
        from types import SimpleNamespace
        source = """[ResourcePaint]
filename = Textures/c=1 f=BC7_UNORM_SRGB t=12345678 d=0123456789abcdef.dds
[FilterPaint]
match_dhash = 0123456789abcdef
match_format = BC7_UNORM_SRGB
[TextureOverrideComponent1]
ps-t3 = ref ResourcePaint
if ps-t3->HammingDistance(FilterPaint) == 0
drawindexed = 3, 0, 0
endif
[TextureOverridePaint]
hash = 12345678
run = CommandListOverride
[CommandListOverride]
if $enabled
this = ref ResourceOther
endif
"""
        mesh = SimpleNamespace(parent=Path('mod'), images=[],
                               refs={'resourcepaint': Path('c=1 f=BC7_UNORM_SRGB t=12345678 d=0123456789abcdef.dds')})
        for enabled, expected in enumerate(('resourcepaint', 'resourceother')):
            result = evaluate.Evaluation(source, {'enabled': enabled}).run()
            slots = {}
            evaluate.project(result, slots)
            apply_overrides(source, mesh, slots, result)
            self.assertEqual(slots['0 3'][1]['3'], expected)

    def test_scoped_cycles_follow_only_reachable_names(self):
        from wuwa.state import switches
        from menu_maker import cycles
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            body = r'''namespace = body
[TextureOverrideComponent0]
if $\one\show
drawindexed = 3, 0, 0
endif
run = CommandList\two\draw
'''
            key = r'''namespace = {}
[KeyShow]
key = P
type = cycle
$\{}\show = 0,1
'''
            docs = [(root/'main.ini', body)]
            for name in ('one', 'two', 'unused'):
                docs.append((root/(name+'.ini'), key.format(name, name)))
                docs.append((root/(name+'data.ini'), 'namespace = '+name+'''
[Constants]
global persist $show = 0
[CommandListDraw]
if $show
drawindexed = 3, 3, 0
endif
'''))
            source = ini.link(docs)[0][1]
            self.assertEqual(len(cycles(root, preview=True, source=source)), 3)
            values = {r'\one\show': 0, r'\two\show': 0, r'\unused\show': 0}
            controls, _ = switches(root, source, values, {r'\two\show': 1})
            self.assertEqual([c['key'] for c in controls], [r'\one\show', r'\two\show'])
            self.assertEqual([d.first for d in evaluate.Evaluation(source, values).run().draws], [3])

    def test_two_banks_require_matched_restore(self):
        import viewer_forms
        body = '''namespace = wardrobe
[TextureOverrideComponent0]
if $a
drawindexed = 3, 0, 0
endif
if $b
drawindexed = 3, 3, 0
endif
[KeyA]
condition = $write
key = X
type = cycle
$a = 0,1
'''
        route = '''namespace = wardrobe
[CommandListAttach]
$pool[0] = $a
$a = $other_a
$pool[1] = $b
$b = $other_b
[CommandListDetach]
$a = $pool[0]
$b = $pool[1]
[CommandListSwap]
$tmp = $a
$a = $other_a
$other_a = $tmp
$tmp = $b
$b = $other_b
$other_b = $tmp
$edit = 3 - $edit
[CommandListFinish]
$write = 0
run = CommandListSwap
$write = 1
'''
        values = dict(a=1, b=0, other_a=0, other_b=1, write=0, edit=1)
        source = ini.link([('body', body), ('route', route)])[0][1]
        profiles = viewer_forms.banks(source, values)
        self.assertEqual([p.adjustable for p in profiles], [{'a','b'}, {'a','b'}])
        self.assertEqual([[d.first for d in evaluate.Evaluation(source, values | p.flags).run().draws]
                          for p in profiles], [[0], [3]])
        broken = ini.link([('body', body), ('route', route.replace('$b = $pool[1]', ''))])[0][1]
        self.assertFalse(viewer_forms.banks(broken, values))

    def test_diagnostics_distinguish_color_binding_and_placeholder(self):
        from wuwa.materials import surface_diagnostics
        from types import SimpleNamespace
        mesh = SimpleNamespace(refs={'resourcecoat': Path('coat.dds')})
        slots = {'0 3': ('3', {}), '3 3': ('4', {'0': 'resourcecoat'}),
                 '6 3': ('5', {}), '9 3': ('6', {'0': 'unknown'})}
        issues = surface_diagnostics('', mesh, slots, '0 3 0\n3 3 0\n6 3 1\n9 3 0',
                                     {1: (None, None, 'eye')})
        self.assertEqual(issues, {(0,3): 'unbound', (3,3): 'ambiguous',
                                  (6,3): 'approximate', (9,3): 'unknown'})

    def test_initially_hidden_mesh_keeps_controls_and_checked_geometry(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            pack(root / 'mod.zip', False)
            with zipfile.ZipFile(root / 'mod.zip') as archive:
                archive.extractall(root / 'mod')
            mod = root / 'mod'
            source = next(mod.rglob('starter.ini'))
            source.write_text(source.read_text().replace('drawindexed = 6, 0, 0',
                'if $show\ndrawindexed = 6, 0, 0\nendif').replace('drawindexed = 6, 6, 0',
                'if $show\ndrawindexed = 6, 6, 0\nendif') + '''
[Constants]
global $show = 0
[KeyShow]
key = A
type = cycle
$show = 0,1
''')
            with patch.object(library, 'WU', root):
                def header(state):
                    payload = viewer_model.prepare(mod, quality=1024, live=True, state=state)
                    return json.loads(payload[4:4+struct.unpack_from('<I', payload)[0]])
                initial = header({})
                self.assertEqual(initial['controls'][0]['key'], 'show')
                self.assertEqual(initial['indices'], 12)
                self.assertFalse(any(p['visible'] for p in initial['parts']))
                self.assertFalse(initial['textures'])
                self.assertIsNone(viewer_model.resident_selection(initial, {'show': 1}))
                shown = header({'show': 1})
                self.assertTrue(all(p['visible'] for p in shown['parts']))
                self.assertEqual(len(shown['textures']), 2)
                self.assertEqual(viewer_model.resident_selection(shown, {'show': 0}), [])
                with self.assertRaises(ValueError):
                    viewer_model.prepare(mod, quality=1024)
                source.write_text(source.read_text().replace('6, 6, 0', '6, 12, 0'))
                with self.assertRaises(ValueError):
                    header({})

    def test_oversized_ini_does_not_hide_other_keys(self):
        from menu_maker import cycles
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            bad = 'value=' + 'x' * 16385
            (root / 'bad.ini').write_text(bad)
            (root / 'good.ini').write_text('''[Constants]
global $show = 0
[KeyShow]
key = A
type = cycle
$show = 0,1
''')
            with self.assertRaisesRegex(ValueError, 'INI limit'):
                ini.parse(bad)
            self.assertEqual([row[2] for row in cycles(root, preview=True)], [('$show',)])

    def test_scoped_filter_and_sheet_materials(self):
        from wuwa.scene import scenes
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            pack(root / 'mod.zip', False)
            with zipfile.ZipFile(root / 'mod.zip') as archive:
                archive.extractall(root / 'mod')
            mod = root / 'mod'
            source = next(mod.rglob('starter.ini'))
            source.write_text(('namespace = body\n' + source.read_text()).replace(
                'ps-t3 = ref ResourceA', r'''hash = 12345678
ps-t[FilterGlobal] = ref Resource\prop\map''').replace(
                'ps-t3 = ref ResourceB', 'hash = 12345678\nrun = CommandListSheet') + '''
[FilterGlobal]
match_format = BC7_UNORM_SRGB
[CommandListSheet]
ps-t0 = ResourceNormal
ps-t2 = ResourcePaint
ps-t9 = ResourceGloss
[ResourceNormal]
filename = Textures/PN.dds
[ResourcePaint]
filename = Textures/PD.dds
[ResourceGloss]
filename = Textures/Shine.dds
''')
            for name in ('PN', 'PD', 'Shine'):
                (source.parent / 'Textures' / (name + '.dds')).write_bytes(
                    (source.parent / 'Textures/Two.dds').read_bytes())
            (source.parent / 'prop.ini').write_text('''namespace = prop
[TextureOverrideComponent0]
hash = 87654321
[ResourceMap]
filename = Textures/One.dds
''')
            with patch.object(library, 'WU', root):
                for live in (False, True):
                    with contextlib.closing(scenes(mod, live=live)) as models:
                        scene = next(models)
                        self.assertEqual(scene.commands.splitlines(), ['0 6 0', '6 6 1'])
                        self.assertEqual(scene.materials[1][0].name, 'PD.dds')

    def test_surface_pass_preserves_nested_user_conditions(self):
        source = """[TextureOverrideComponent0]
run = CommandListSurface
if $enabled
    if ps-t1->format == 99 && ps-t2->format == 87
        run = CommandListGeometry
    else
        drawindexed = 3, 0, 0
    endif
endif
if $unknown && ps-t1->format == 99
    drawindexed = 3, 6, 0
endif
[CommandListSurface]
ResourceSaved = ref ps-t1
local $main = o0->format == 10 && ps-t1->format == 99 && ps-t2->format == 87
if $main
    if $style == 1
        ps-t[Filter_C0_D_123] = ref ResourceB
    else
        ps-t[Filter_C0_D_123] = ref ResourceA
    endif
elif ps-t0->format == 99
    ps-t[Filter_C0_D_123] = ref ResourceOutline
endif
[CommandListGeometry]
drawindexed = 3, 0, 0
ps-t1 = ref ResourceSaved
"""
        for style, name in enumerate(('resourcea', 'resourceb')):
            result = evaluate.Evaluation(source, {'enabled': 1, 'style': style}).run()
            self.assertEqual([(d.first, dict(d.bindings)) for d in result.draws],
                             [(0, {'diffuse': name})])
            self.assertIn('inferred surface pass', result.diagnostics)
        self.assertFalse(evaluate.Evaluation(source, {'enabled': 0, 'style': 1}).run().draws)

    def test_generated_position_uses_bind_pose_and_local_atlas(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            pack(root / 'mod.zip', False)
            with zipfile.ZipFile(root / 'mod.zip') as archive:
                archive.extractall(root / 'mod')
            mod = root / 'mod'
            source = next(mod.rglob('starter.ini'))
            source.write_text(source.read_text().replace('ps-t3 = ref ResourceA', """
run = CommandListBind
vb0 = ResourceGenerated
""") + """
[CommandListGenerate]
ResourceGenerated = copy ResourcePositionRW
""")
            texture = source.parent / 'Textures' / 'One.dds'
            texture.rename(texture.with_name('Components-0 t=12345678.dds'))
            with patch.object(library, 'WU', root):
                from wuwa.scene import scenes
                with contextlib.closing(scenes(mod, live=True)) as models:
                    scene = next(models)
                    self.assertEqual(scene.materials[1][0].name, 'Components-0 t=12345678.dds')
                    self.assertEqual(scene.materials[2][0].name, 'Two.dds')
                    self.assertEqual(scene.buffers / 'Position.buf', source.parent / 'Meshes/Position.buf')

    def test_scoped_calls_restore_and_unknown(self):
        main = r'''namespace = main
[TextureOverrideComponent0]
ps-t3 = ref ResourceOriginal
run = SnapshotInitialTextures
run = CommandList\one\bind
drawindexed = 3, 0, 0
run = RestoreInitialTextures
drawindexed = 3, 3, 0
run = CommandList\two\bind
drawindexed = 3, 6, 0
if $unknown
drawindexed = 3, 9, 0
else
drawindexed = 3, 12, 0
endif
'''
        child = '''namespace = {}
[CommandListBind]
run = CommandListNested
[CommandListNested]
ResourceSaved = ref ps-t3
ps-t3 = ref ResourceColor
run = CommandListNested
'''
        docs = ini.link([('main', main), ('one', child.format('one')), ('two', child.format('two'))])
        result = evaluate.Evaluation(docs[0][1], {}).run()
        self.assertEqual([dict(d.bindings)['3'] for d in result.draws],
                         [r'resource\one\color', 'resourceoriginal', r'resource\two\color'])
        self.assertIn('recursive call', result.diagnostics)
        self.assertIn('$unknown', result.diagnostics)

    def test_position_change_and_material_switch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            pack(root / 'mod.zip', False)
            with zipfile.ZipFile(root / 'mod.zip') as archive:
                archive.extractall(root / 'mod')
            mod = root / 'mod'
            source = next(mod.rglob('starter.ini'))
            pos = source.parent / 'Meshes/Position.buf'
            alt = pos.with_name('other.bin')
            data = bytearray(pos.read_bytes())
            struct.pack_into('<f', data, 0, -27)
            alt.write_bytes(data)
            source.write_text(source.read_text().replace('ps-t3 = ref ResourceA', '''
if $shape
vb0 = ResourceAlt
else
vb0 = ResourceXYZ
endif
if $paint
ps-t3 = ref ResourceB
else
ps-t3 = ref ResourceA
endif''') + '''
[ResourceAlt]
filename = Meshes/other.bin
[Constants]
global $paint = 0
global $shape = 0
[KeyShape]
key = A
type = cycle
$shape = 0,1
[KeyPaint]
key = B
type = cycle
$paint = 0,1
''')
            with patch.object(library, 'WU', root):
                def header(state):
                    _, payload = viewer_model.load(mod, quality=1024, live=True, state=state)
                    return json.loads(payload[4:4+struct.unpack_from('<I', payload)[0]])
                initial = header({})
                self.assertIsNone(viewer_model.resident_selection(initial, {'shape': 1}))
                self.assertIsNone(viewer_model.resident_selection(initial, {'paint': 1}))
                self.assertNotEqual(header({'shape': 1})['geometry'], initial['geometry'])
                self.assertEqual(header({'paint': 1})['geometry'], initial['geometry'])
                self.assertEqual(header({})['geometry'], initial['geometry'])

    def test_resource_alias_and_repeated_passes(self):
        source = '''[TextureOverrideComponent0]
ResourceAlias = ref ResourceA
ps-t3 = ref ResourceAlias
drawindexed = 3, 0, 0
ps-t3 = ref ResourceB
drawindexed = 3, 0, 0
'''
        result = evaluate.Evaluation(source, {}).run()
        self.assertEqual([dict(draw.bindings)['3'] for draw in result.draws], ['resourcea', 'resourceb'])
        self.assertNotEqual(result.draws[0].origin, result.draws[1].origin)
        evaluate.project(result)
        self.assertIn('competing passes', result.diagnostics)

    def test_sibling_dhash_is_a_scoped_diffuse_lookup(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            pack(root / 'mod.zip', False)
            with zipfile.ZipFile(root / 'mod.zip') as archive:
                archive.extractall(root / 'mod')
            mod = root / 'mod'
            source = next(mod.rglob('starter.ini'))
            source.write_text(source.read_text().replace('ps-t3 = ref ResourceA',
                              'hash = 12345678\n' + r'run = CommandList\SiblingDHash\Color\SiblingDHash_Tint'))
            (source.parent / 'lookup.ini').write_text(r"""
namespace = SiblingDHash\Color
[TextureOverrideComponent42]
hash = 87654321
[CommandListSiblingDHash_Tint]
ps-t[Filter_C0_D_12345678] = ref ResourceColor
drawindexed = 3, 0, 0
[ResourceColor]
filename = Textures/Two.dds
""")
            _, mesh, text = modelcover.wuwa_inputs(mod)[0][0]
            linked = viewer_rules.sibling_bindings(mod, mesh, text, {})
            result = evaluate.Evaluation(linked, {}).run()
            self.assertEqual(len(result.draws), 2)
            bindings = dict(result.draws[0].bindings)
            self.assertEqual(mesh.refs[bindings['diffuse']].name, 'Two.dds')
            self.assertEqual(bindings['lookup'], bindings['diffuse'])
            self.assertNotIn('lookup', dict(result.draws[1].bindings))
            from wuwa.materials import foreign_filters
            from wuwa.scene import scenes
            self.assertIn(bindings['diffuse'], foreign_filters(linked))
            with patch.object(library, 'WU', root):
                for live in (False, True):
                    with contextlib.closing(scenes(mod, live=live)) as models:
                        scene = next(models)
                        material = int(scene.commands.splitlines()[0].split()[2])
                        self.assertEqual(scene.materials[material][0].name, 'Two.dds')

    def test_multiple_buffer_sets_and_signed_base_vertex(self):
        from wuwa.scene import scenes
        from contextlib import closing
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            pack(root / 'mod.zip', False)
            with zipfile.ZipFile(root / 'mod.zip') as archive:
                archive.extractall(root / 'mod')
            mod = root / 'mod'
            source = next(mod.rglob('starter.ini'))
            folder = source.parent / 'Meshes'
            (folder / 'pos.bin').write_bytes(struct.pack('<fff', 1, 0, 10) * 4)
            (folder / 'tex.bin').write_bytes(struct.pack('<ee12x', .25, .75) * 4)
            (folder / 'idx.bin').write_bytes(struct.pack('<3H', 1, 2, 3))
            source.write_text(source.read_text().replace(
                'drawindexed = 6, 0, 0', 'drawindexed = 3, 0, 4\nrun = CommandListOther'
            ).replace('drawindexed = 6, 6, 0', 'drawindexed = 3, 6, 0') + '''
[CommandListOther]
run = CommandListSwitch
ps-t3 = ref ResourceB
drawindexed = 3, 0, -1
[CommandListSwitch]
vb0 = ResourceAlt
vb2 = ResourceAltUV
ib = ResourceAltIB
[ResourceAlt]
filename = Meshes/pos.bin
[ResourceAltUV]
filename = Meshes/tex.bin
[ResourceAltIB]
format = R16_UINT
filename = Meshes/idx.bin
''')
            info = source.stat()
            self.assertTrue(modelcover.geometry_migration_needed(source, info.st_size, info.st_mtime_ns))
            with patch.object(library, 'WU', root):
                for kwargs in ({'inputs': modelcover.wuwa_inputs(mod)}, {'live': True}):
                    with closing(scenes(mod, **kwargs)) as candidates:
                        scene = next(candidates)
                        self.assertEqual(struct.unpack('<9I', (scene.buffers / 'Index.buf').read_bytes()),
                                         (4, 5, 6, 8, 9, 10, 4, 5, 6))
                        self.assertEqual(struct.unpack_from('<ee', (scene.buffers / 'TexCoord.buf').read_bytes(), 128),
                                         (.25, .75))
                        self.assertEqual([scene.materials[int(row.split()[2])][0].name
                                          for row in scene.commands.splitlines()],
                                         ['One.dds', 'Two.dds', 'Two.dds'])
                _, data = viewer_model.load(mod, quality=1024, live=True)
                header = json.loads(data[4:4+struct.unpack_from('<I', data)[0]])
                self.assertEqual([d['start'] for d in header['parts']], [0, 3, 6])
                (folder / 'idx.bin').write_bytes(struct.pack('<3H', 0, 2, 3))
                with self.assertRaises(ValueError):
                    viewer_model.load(mod, quality=1024)

    def test_form_and_key_metadata_from_linked_sections_only(self):
        import viewer_forms
        from wuwa.state import switches
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            source = root / 'mod.ini'
            text = '''[Constants]
global $bank = 1
global $a = 1
global $b = 0
global $c = 0
global $d = 1
global $cape = 1
[CommandListSelect]
if $bank == 2
$show = $b
$shade = $d
else
$show = $a
$shade = $c
endif
[TextureOverrideComponent0]
run = CommandListDraw
[CommandListDraw]
if $show
drawindexed = 3, 0, 0
endif
if $shade
ps-t3 = ref ResourceRed
endif
if $cape
drawindexed = 3, 3, 0
endif
; Cape visibility
[KeyCape]
key = P
type = cycle
$cape = 0,1 ; Hidden, Shown
'''
            linked = ini.link([(source, text)])[0][1]
            program = ini.Source('', linked.sections, linked.file)
            values = viewer_rules.local_values(program, {})
            profiles = viewer_forms.banks(program, values)
            self.assertEqual([p.aliases['show'] for p in profiles], ['a', 'b'])
            controls, _ = switches(root, program, values, {'cape': 0}, profiles[0], root)
            self.assertEqual(controls[0]['name'], 'Cape visibility')
            self.assertEqual(controls[0]['options'], ['Hidden', 'Shown'])
            self.assertEqual(values['cape'], 0)

    def test_shared_object_with_qualified_selector(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            pack(root / 'mod.zip', False)
            mod = root / 'mod'
            for index in (1, 2):
                directory = mod / str(index)
                with zipfile.ZipFile(root / 'mod.zip') as archive:
                    archive.extractall(directory)
                source = next(directory.rglob('starter.ini'))
                text = source.read_text().replace('[TextureOverrideComponent0]',
                                                  '[TextureOverrideComponent0]\nhash = abcdef12')
                text = text.replace('drawindexed =', f'if $\\shared\\mode == {index}\ndrawindexed =')
                text = text.replace('6, 0, 0', '6, 0, 0\nendif').replace('6, 6, 0', '6, 6, 0\nendif')
                source.write_text(text)
            (mod / 'master.ini').write_text('namespace = shared\n[Constants]\nglobal persist $mode = 1')
            with patch.object(library, 'WU', root):
                self.assertEqual(modelcover.wuwa_inputs(mod)[1][r'\shared\mode'], 1)
                def header(form):
                    _, payload = viewer_model.load(mod, quality=1024, live=True, form=form)
                    return json.loads(payload[4:4+struct.unpack_from('<I', payload)[0]])
                first, second = header(0), header(1)
                self.assertEqual(first['forms'], 2)
                self.assertNotEqual(first['geometry'], second['geometry'])
                self.assertEqual(header(0)['geometry'], first['geometry'])
