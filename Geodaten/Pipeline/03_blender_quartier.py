"""Schritt 3: Quartier in Blender zusammensetzen und fuer Unreal exportieren.

Aufruf (im Hintergrund, die offene Blender-Sitzung bleibt unberuehrt):
    "C:\\Program Files\\Blender Foundation\\Blender 5.3\\blender.exe" -b --factory-startup --python 03_blender_quartier.py

Liest  Geodaten/Aufbereitet/meshes/*.obj, gebaeude_lod2.json, ursprung.json
Schreibt Geodaten/Blender/Quartier_Reherweg.blend und Geodaten/Blender/Export/*.fbx (Meter, Z oben)
"""
import json
import os

import bmesh
import bpy

HIER = os.path.dirname(os.path.abspath(__file__))
AUS = os.path.normpath(os.path.join(HIER, '..', 'Aufbereitet'))
BLEND = os.path.normpath(os.path.join(HIER, '..', 'Blender'))
EXPORT = os.path.join(BLEND, 'Export')
os.makedirs(EXPORT, exist_ok=True)
U = json.load(open(os.path.join(AUS, 'ursprung.json'), encoding='utf-8'))
H0 = U['H0']

FARBEN = {  # nur Vorschau in Blender; in Unreal werden Megascans-Materialien zugewiesen
    'M_Gelaende_B': (0.18, 0.25, 0.10), 'M_Gelaende_C': (0.3, 0.3, 0.3), 'M_Asphalt': (0.08, 0.08, 0.085),
    'M_Bordstein': (0.45, 0.45, 0.44), 'M_Gehwegpflaster': (0.35, 0.32, 0.30), 'M_Betonpflaster': (0.40, 0.38, 0.35),
    'M_Fassade': (0.75, 0.72, 0.66), 'M_Dach': (0.35, 0.12, 0.08), 'M_Gebaeudesockel': (0.3, 0.3, 0.3),
    'M_Bestand_Fassade': (0.85, 0.80, 0.70), 'M_Bestand_Dach': (0.25, 0.25, 0.27),
}


def material(name):
    m = bpy.data.materials.get(name)
    if m is None:
        m = bpy.data.materials.new(name)
    if not m.get("eingerichtet"):
        m["eingerichtet"] = True
        m.use_nodes = True
        bsdf = next(n for n in m.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
        r, g, b = FARBEN.get(name, (0.5, 0.5, 0.5))
        bsdf.inputs['Base Color'].default_value = (r, g, b, 1)
        bsdf.inputs['Roughness'].default_value = 0.85
        m.diffuse_color = (r, g, b, 1)
    return m


def sammlung(name):
    c = bpy.data.collections.get(name) or bpy.data.collections.new(name)
    if c.name not in bpy.context.scene.collection.children:
        bpy.context.scene.collection.children.link(c)
    return c


def obj_import(datei, ziel):
    vorher = set(bpy.data.objects)
    bpy.ops.wm.obj_import(filepath=os.path.join(AUS, 'meshes', datei), forward_axis='Y', up_axis='Z',
                          validate_meshes=False)
    neu = [o for o in bpy.data.objects if o not in vorher]
    for o in neu:
        for c in list(o.users_collection):
            c.objects.unlink(o)
        ziel.objects.link(o)
        # OBJ-Materialien durch die benannten ersetzen
        for slot in o.material_slots:
            if slot.material:
                basis = slot.material.name.split('.')[0]
                slot.material = material(basis)
        for p in o.data.polygons:
            p.use_smooth = o.name.startswith('gelaende')
    return neu


def box_uv(bm):
    """Weltbezogene Box-Projektion, 1 UV-Einheit = 1 m"""
    uv = bm.loops.layers.uv.verify()
    for f in bm.faces:
        n = f.normal
        ax = max(range(3), key=lambda i: abs(n[i]))
        for l in f.loops:
            co = l.vert.co
            if ax == 2:
                l[uv].uv = (co.x, co.y)
            elif ax == 0:
                l[uv].uv = (co.y * (1 if n.x > 0 else -1), co.z)
            else:
                l[uv].uv = (co.x * (-1 if n.y > 0 else 1), co.z)


def gebaeude_mesh(name, liste, mats, ziel):
    bm = bmesh.new()
    for g in liste:
        teil = bmesh.new()
        for f in g['flaechen']:
            ring = f['ringe'][0]
            vs = [teil.verts.new((p[0], p[1], p[2] - H0)) for p in ring]
            if len(vs) < 3:
                continue
            try:
                face = teil.faces.new(vs)
            except ValueError:
                continue
            face.material_index = {'dach': 1, 'boden': 2}.get(f['art'], 0)
        bmesh.ops.remove_doubles(teil, verts=teil.verts, dist=0.01)
        bmesh.ops.dissolve_degenerate(teil, edges=teil.edges, dist=0.001)
        bmesh.ops.recalc_face_normals(teil, faces=teil.faces)
        me = bpy.data.meshes.new('tmp')
        teil.to_mesh(me)
        teil.free()
        bm.from_mesh(me)
        bpy.data.meshes.remove(me)
    box_uv(bm)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    for m in mats:
        me.materials.append(material(m))
    ob = bpy.data.objects.new(name, me)
    ziel.objects.link(ob)
    return ob


def main():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.unit_settings.system = 'METRIC'
    sc.unit_settings.scale_length = 1.0

    c_gel = sammlung('Gelaende')
    c_str = sammlung('Strassenraum')
    c_geb = sammlung('Gebaeude')
    c_ziel = sammlung('Bestand_Reherweg_22_26')

    for d in ('gelaende_B.obj', 'gelaende_C.obj'):
        obj_import(d, c_gel)
    for d in ('fahrbahn.obj', 'bordstein.obj', 'gehweg.obj', 'wege.obj'):
        obj_import(d, c_str)
    # Schritt 5: trassierter Reherweg und Ausstattung, je Datei ein Objekt
    for d in ('strassenraum_reherweg.obj', 'leuchte.obj', 'schacht.obj'):
        if os.path.exists(os.path.join(AUS, 'meshes', d)):
            teile = obj_import(d, c_str)
            bpy.ops.object.select_all(action='DESELECT')
            for o in teile:
                o.select_set(True)
            bpy.context.view_layer.objects.active = teile[0]
            bpy.ops.object.join()
            teile[0].name = d[:-4]
            teile[0].data.name = d[:-4]

    # Kanten und Randschuerzen mit ihrer Flaeche vereinen
    for name in [o.name for o in bpy.data.objects]:
        for endung in ('_kante', '_rand'):
            o = bpy.data.objects.get(name)
            if o and name.endswith(endung):
                haupt = bpy.data.objects.get(name[:-len(endung)])
                if haupt:
                    bpy.ops.object.select_all(action='DESELECT')
                    o.select_set(True)
                    haupt.select_set(True)
                    bpy.context.view_layer.objects.active = haupt
                    bpy.ops.object.join()

    geb = json.load(open(os.path.join(AUS, 'gebaeude_lod2.json'), encoding='utf-8'))
    ziel = [g for g in geb if g['ziel']]
    b = [g for g in geb if g['zone'] == 'B' and not g['ziel']]
    c = [g for g in geb if g['zone'] == 'C']
    for g in ziel:
        nr = 'Reherweg_22' if g['alkis'] == 'DENIAL4200004yNJ' else 'Reherweg_24_26'
        gebaeude_mesh('Bestand_' + nr, [g], ['M_Bestand_Fassade', 'M_Bestand_Dach', 'M_Gebaeudesockel'], c_ziel)
    gebaeude_mesh('Quartier_B_Gebaeude', b, ['M_Fassade', 'M_Dach', 'M_Gebaeudesockel'], c_geb)
    gebaeude_mesh('Kulisse_C_Gebaeude', c, ['M_Fassade', 'M_Dach', 'M_Gebaeudesockel'], c_geb)

    for o in bpy.data.objects:
        print(f'{o.name:28s} {len(o.data.vertices):8d} Punkte {len(o.data.polygons):8d} Flaechen')

    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(BLEND, 'Quartier_Reherweg.blend'))

    # FBX je Objekt, Ursprung bleibt im Nullpunkt (alle Teile passen ohne Verschieben zusammen)
    for o in bpy.data.objects:
        bpy.ops.object.select_all(action='DESELECT')
        o.select_set(True)
        bpy.context.view_layer.objects.active = o
        bpy.ops.export_scene.fbx(filepath=os.path.join(EXPORT, o.name + '.fbx'), use_selection=True,
                                 apply_unit_scale=True, apply_scale_options='FBX_SCALE_UNITS',
                                 mesh_smooth_type='FACE', use_triangles=True, add_leaf_bones=False,
                                 bake_anim=False, path_mode='STRIP')
    print('Export fertig:', EXPORT)


main()
