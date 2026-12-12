"""Schritt 4: Quartier Reherweg in Unreal 5.8 aufbauen (Projekt Entwurfsbegehung).

Aufruf ohne Editor-Fenster:
    UnrealEditor-Cmd.exe Entwurfsbegehung.uproject -run=pythonscript -script="<Pfad>/04_unreal_aufbauen.py"
oder im offenen Editor: Datei > Python-Skript ausfuehren.

Legt an:
    /Game/Hameln/Geometrie     Nanite-Meshes aus Blender (Gelaende, Strassenraum, LoD2-Gebaeude)
    /Game/Hameln/Materialien   Boden-, Gelaende- und Gebaeudematerialien (weltbezogen projiziert)
    /Game/Hameln/Texturen      Orthophoto Kulisse, Bodenmaske
    /Game/Hameln/Begehung_Reherweg  Karte mit Licht (Sonnenstand Hameln), Baeumen und Startpunkt
"""
import csv
import json
import math
import os
import random

import unreal

HIER = os.path.dirname(os.path.abspath(__file__))
GEO = os.path.normpath(os.path.join(HIER, '..'))
AUF = os.path.join(GEO, 'Aufbereitet')
EXPORT = os.path.join(GEO, 'Blender', 'Export')
U = json.load(open(os.path.join(AUF, 'ursprung.json'), encoding='utf-8'))
H0 = U['H0']

WURZEL = '/Game/Hameln'
GEOM = WURZEL + '/Geometrie'
MAT = WURZEL + '/Materialien'
TEX = WURZEL + '/Texturen'
KARTE = WURZEL + '/Begehung_Reherweg'
QUIXEL = '/Game/Scheessel_Garten/Quixel/Boden/'

at = unreal.AssetToolsHelpers.get_asset_tools()
eal = unreal.EditorAssetLibrary
mel = unreal.MaterialEditingLibrary


def log(*a):
    unreal.log('[Hameln] ' + ' '.join(str(x) for x in a))


# ----------------------------------------------------------------------------- Import
def importieren(datei, ziel, name=None, textur=False, srgb=True, maske=False):
    t = unreal.AssetImportTask()
    t.filename = datei
    t.destination_path = ziel
    if name:
        t.destination_name = name
    t.automated = True
    t.replace_existing = True
    t.save = False
    at.import_asset_tasks([t])
    pfade = list(t.imported_object_paths)
    if textur and pfade:
        tx = unreal.load_asset(pfade[0])
        tx.set_editor_property('srgb', srgb)
        if maske:
            tx.set_editor_property('compression_settings', unreal.TextureCompressionSettings.TC_MASKS)
        tx.set_editor_property('lod_group', unreal.TextureGroup.TEXTUREGROUP_WORLD)
        tx.set_editor_property('never_stream', False)
    return pfade


def meshes_importieren():
    netz = {}
    for f in sorted(os.listdir(EXPORT)):
        if not f.endswith('.fbx'):
            continue
        name = 'SM_' + f[:-4]
        pfade = importieren(os.path.join(EXPORT, f), GEOM, name)
        sm = None
        for p in pfade:
            a = unreal.load_asset(p)
            if isinstance(a, unreal.StaticMesh):
                sm = a
        if sm is None:
            log('kein StaticMesh aus', f, pfade)
            continue
        ns = sm.get_editor_property('nanite_settings')
        ns.set_editor_property('enabled', True)
        ns.set_editor_property('keep_percent_triangles', 1.0)
        # Die Kollision entsteht aus dem Fallback-Netz. Mit "Auto" vereinfacht Unreal es so stark,
        # dass Gelaende und Strassen Loecher bekommen (Figur faellt durch). Darum feste Anteile.
        ns.set_editor_property('fallback_target', unreal.NaniteFallbackTarget.PERCENT_TRIANGLES)
        ns.set_editor_property('fallback_percent_triangles', 0.25 if f.startswith('gelaende_C') else 1.0)
        sm.set_editor_property('nanite_settings', ns)
        bs = sm.get_editor_property('body_setup')
        if bs:
            bs.set_editor_property('collision_trace_flag', unreal.CollisionTraceFlag.CTF_USE_COMPLEX_AS_SIMPLE)
        b = sm.get_bounds()
        log(f'{name}: Ausdehnung {b.box_extent.x * 2 / 100:.0f} x {b.box_extent.y * 2 / 100:.0f} m, '
            f'Mitte {b.origin.x / 100:.0f}/{b.origin.y / 100:.0f}')
        netz[f[:-4]] = sm
    return netz


# ----------------------------------------------------------------------------- Materialien
def neues_material(name):
    pfad = f'{MAT}/{name}'
    if eal.does_asset_exist(pfad):
        eal.delete_asset(pfad)
    m = at.create_asset(name, MAT, unreal.Material, unreal.MaterialFactoryNew())
    # Nutzungsflags vorab setzen: im Spielmodus kann Unreal sie nicht nachtragen
    for fl in ('used_with_nanite', 'used_with_static_lighting', 'used_with_instanced_static_meshes'):
        eig(m, fl, True)
    return m


def ausdruck(m, klasse, x, y, **props):
    e = mel.create_material_expression(m, klasse, x, y)
    for k, v in props.items():
        e.set_editor_property(k, v)
    return e


def sampler_typ(tex):
    cs = tex.get_editor_property('compression_settings')
    if cs == unreal.TextureCompressionSettings.TC_NORMALMAP:
        return unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL
    if cs == unreal.TextureCompressionSettings.TC_MASKS:
        return unreal.MaterialSamplerType.SAMPLERTYPE_MASKS
    if cs == unreal.TextureCompressionSettings.TC_GRAYSCALE:
        return unreal.MaterialSamplerType.SAMPLERTYPE_LINEAR_GRAYSCALE if not tex.get_editor_property('srgb') else unreal.MaterialSamplerType.SAMPLERTYPE_GRAYSCALE
    if not tex.get_editor_property('srgb'):
        return unreal.MaterialSamplerType.SAMPLERTYPE_LINEAR_COLOR
    return unreal.MaterialSamplerType.SAMPLERTYPE_COLOR


def tex_param(m, name, tex, uv, x, y):
    e = ausdruck(m, unreal.MaterialExpressionTextureSampleParameter2D, x, y,
                 parameter_name=name, texture=tex, sampler_type=sampler_typ(tex))
    mel.connect_material_expressions(uv, '', e, 'UVs')
    return e


def welt_uv(m, kachel_name, kachel_m, x, y, versatz=None):
    """UV = Weltposition XY / (Kachel in m * 100)"""
    wp = ausdruck(m, unreal.MaterialExpressionWorldPosition, x - 600, y)
    rg = ausdruck(m, unreal.MaterialExpressionComponentMask, x - 450, y, r=True, g=True, b=False, a=False)
    mel.connect_material_expressions(wp, '', rg, '')
    k = ausdruck(m, unreal.MaterialExpressionScalarParameter, x - 450, y + 100, parameter_name=kachel_name,
                 default_value=kachel_m * 100.0)
    d = ausdruck(m, unreal.MaterialExpressionDivide, x - 300, y)
    mel.connect_material_expressions(rg, '', d, 'A')
    mel.connect_material_expressions(k, '', d, 'B')
    if versatz is None:
        return d
    v = ausdruck(m, unreal.MaterialExpressionConstant2Vector, x - 300, y + 100, r=versatz[0], g=versatz[1])
    s = ausdruck(m, unreal.MaterialExpressionAdd, x - 150, y)
    mel.connect_material_expressions(d, '', s, 'A')
    mel.connect_material_expressions(v, '', s, 'B')
    return s


def textursatz(m, praefix, uv, x, y, satz):
    """liefert (Farbe, Normal, ORM) Ausdruecke"""
    f = tex_param(m, praefix + 'Farbe', satz['B'], uv, x, y)
    n = tex_param(m, praefix + 'Normal', satz['N'], uv, x, y + 250)
    o = tex_param(m, praefix + 'ORM', satz['ORM'], uv, x, y + 500)
    return f, n, o


def farbton(m, farbe, name, x, y, standard=(1, 1, 1)):
    t = ausdruck(m, unreal.MaterialExpressionVectorParameter, x, y + 150, parameter_name=name,
                 default_value=unreal.LinearColor(*standard, 1))
    mul = ausdruck(m, unreal.MaterialExpressionMultiply, x + 200, y)
    mel.connect_material_expressions(farbe, 'RGB', mul, 'A')
    mel.connect_material_expressions(t, '', mul, 'B')
    return mul


def satz(kennung):
    return {k: unreal.load_asset(f'{QUIXEL}T_{kennung}_{k}') for k in ('B', 'N', 'ORM')}


def material_boden(name, satz_tex, kachel_m, ton=(1, 1, 1)):
    """Weltbezogene Draufsicht-Projektion fuer Fahrbahn, Gehweg, Bordstein, Wege"""
    m = neues_material(name)
    uv = welt_uv(m, 'Kachel_cm', kachel_m, -800, 0)
    f, n, o = textursatz(m, '', uv, -600, 0, satz_tex)
    bc = farbton(m, f, 'Farbton', -300, 0, ton)
    mel.connect_material_property(bc, '', unreal.MaterialProperty.MP_BASE_COLOR)
    mel.connect_material_property(n, 'RGB', unreal.MaterialProperty.MP_NORMAL)
    mel.connect_material_property(o, 'R', unreal.MaterialProperty.MP_AMBIENT_OCCLUSION)
    mel.connect_material_property(o, 'G', unreal.MaterialProperty.MP_ROUGHNESS)
    mel.connect_material_property(o, 'B', unreal.MaterialProperty.MP_METALLIC)
    mel.recompile_material(m)
    return m


def material_gelaende_b(maske):
    """Rasen mit Erde/Beet aus Bodenmaske (Blau = Wald/Acker), weltbezogen"""
    m = neues_material('M_Hameln_Gelaende_B')
    uv = welt_uv(m, 'Kachel_cm', 3.0, -1400, 0)
    rasen = textursatz(m, 'Rasen_', uv, -1100, 0, satz('tkynejer'))
    erde = textursatz(m, 'Erde_', uv, -1100, 800, satz('omsvgjp0'))
    # Maskenkoordinaten: u = (X/100 + 300)/600, v = (Y/100 + 300)/600
    muv = welt_uv(m, 'Maske_cm', 600.0, -1400, 1600, versatz=(0.5, 0.5))
    mt = ausdruck(m, unreal.MaterialExpressionTextureSampleParameter2D, -1100, 1600, parameter_name='Bodenmaske',
                  texture=maske, sampler_type=unreal.MaterialSamplerType.SAMPLERTYPE_MASKS)
    mel.connect_material_expressions(muv, '', mt, 'UVs')
    alpha = mt  # Kanal B
    for prop, (a, b, kanal) in {
        unreal.MaterialProperty.MP_BASE_COLOR: (rasen[0], erde[0], 'RGB'),
        unreal.MaterialProperty.MP_NORMAL: (rasen[1], erde[1], 'RGB'),
    }.items():
        l = ausdruck(m, unreal.MaterialExpressionLinearInterpolate, -500, 0 if 'BASE' in str(prop) else 300)
        mel.connect_material_expressions(a, kanal, l, 'A')
        mel.connect_material_expressions(b, kanal, l, 'B')
        mel.connect_material_expressions(alpha, 'B', l, 'Alpha')
        mel.connect_material_property(l, '', prop)
    lo = ausdruck(m, unreal.MaterialExpressionLinearInterpolate, -500, 600)
    mel.connect_material_expressions(rasen[2], 'RGB', lo, 'A')
    mel.connect_material_expressions(erde[2], 'RGB', lo, 'B')
    mel.connect_material_expressions(alpha, 'B', lo, 'Alpha')
    for kanal, prop in (('R', unreal.MaterialProperty.MP_AMBIENT_OCCLUSION),
                        ('G', unreal.MaterialProperty.MP_ROUGHNESS)):
        cm = ausdruck(m, unreal.MaterialExpressionComponentMask, -300, 600 + (0 if kanal == 'R' else 100),
                      r=kanal == 'R', g=kanal == 'G', b=False, a=False)
        mel.connect_material_expressions(lo, '', cm, '')
        mel.connect_material_property(cm, '', prop)
    mel.recompile_material(m)
    return m


def material_luftbild(name, tex, groesse_m):
    """Orthophoto weltbezogen ueber die Zone gelegt (Kulisse)"""
    m = neues_material(name)
    uv = welt_uv(m, 'Zone_cm', groesse_m, -800, 0, versatz=(0.5, 0.5))
    t = tex_param(m, 'Luftbild', tex, uv, -500, 0)
    h = ausdruck(m, unreal.MaterialExpressionScalarParameter, -500, 250, parameter_name='Helligkeit', default_value=0.85)
    mul = ausdruck(m, unreal.MaterialExpressionMultiply, -250, 0)
    mel.connect_material_expressions(t, 'RGB', mul, 'A')
    mel.connect_material_expressions(h, '', mul, 'B')
    mel.connect_material_property(mul, '', unreal.MaterialProperty.MP_BASE_COLOR)
    r = ausdruck(m, unreal.MaterialExpressionConstant, -250, 200, r=0.95)
    mel.connect_material_property(r, '', unreal.MaterialProperty.MP_ROUGHNESS)
    mel.recompile_material(m)
    return m


def material_einfarbig(name, farbe, rauheit):
    m = neues_material(name)
    c = ausdruck(m, unreal.MaterialExpressionVectorParameter, -400, 0, parameter_name='Farbe',
                 default_value=unreal.LinearColor(*farbe, 1))
    r = ausdruck(m, unreal.MaterialExpressionScalarParameter, -400, 200, parameter_name='Rauheit', default_value=rauheit)
    mel.connect_material_property(c, '', unreal.MaterialProperty.MP_BASE_COLOR)
    mel.connect_material_property(r, '', unreal.MaterialProperty.MP_ROUGHNESS)
    mel.recompile_material(m)
    return m


def putz_satz(kennung='th0mecug'):
    """Megascans 'Plaster Wall' aus Fab, falls im Projekt"""
    reg = unreal.AssetRegistryHelpers.get_asset_registry()
    s = {}
    for a in reg.get_assets_by_path('/Game/Fab/Megascans/Surfaces', recursive=True):
        n = str(a.asset_name)
        if kennung in n and str(a.asset_class_path.asset_name) == 'Texture2D':
            for k in ('B', 'N', 'H'):
                if n.endswith('_' + k):
                    s[k] = unreal.load_asset(str(a.package_name))
    return s if 'B' in s and 'N' in s else None


PUTZ_UV = []  # letzter Putz-UV-Knoten (fuer echte Tiefe in 06)


def fassade_aufbauen(m, farbe, rauheit):
    """Neutraler Putz ohne erfundene Fenster: Grundfarbe, je Gebaeude leicht anders getoent
    (grobes Rauschen ueber Weltposition) und feine Putzkoernung. Ersetzt das flache Weiss."""
    c = ausdruck(m, unreal.MaterialExpressionVectorParameter, -900, 0, parameter_name='Farbe',
                 default_value=unreal.LinearColor(*farbe, 1))
    grob = ausdruck(m, unreal.MaterialExpressionNoise, -900, 200, scale=0.0012, levels=2,
                    output_min=0.82, output_max=1.08, quality=1)
    fein = ausdruck(m, unreal.MaterialExpressionNoise, -900, 400, scale=0.6, levels=3,
                    output_min=0.93, output_max=1.0, quality=1)
    m1 = ausdruck(m, unreal.MaterialExpressionMultiply, -600, 100)
    mel.connect_material_expressions(c, '', m1, 'A')
    mel.connect_material_expressions(grob, '', m1, 'B')
    m2 = ausdruck(m, unreal.MaterialExpressionMultiply, -400, 200)
    mel.connect_material_expressions(m1, '', m2, 'A')
    mel.connect_material_expressions(fein, '', m2, 'B')
    r = ausdruck(m, unreal.MaterialExpressionScalarParameter, -400, 400, parameter_name='Rauheit', default_value=rauheit)
    putz = putz_satz()
    if putz:
        # Megascans-Putz (Fab, frei) als Struktur: Wuerfelprojektion ueber Weltposition, 2-m-Kachel,
        # Helligkeit des Scans moduliert die Grundfarbe, Normalen geben echte Putztiefe.
        # Abtastung ueber normale TextureSample-Knoten (Raytracing verbietet Sample() im Custom-Knoten)
        wp = ausdruck(m, unreal.MaterialExpressionWorldPosition, -1300, 700)
        wn = ausdruck(m, unreal.MaterialExpressionVertexNormalWS, -1300, 800)
        cuv = ausdruck(m, unreal.MaterialExpressionCustom, -1100, 700)
        cuv.set_editor_property('code', 'float3 n = abs(Nw); float2 uv = (n.x > n.y ? P.yz : P.xz) / 200.0;\n'
                                        'if (n.z > max(n.x, n.y)) uv = P.xy / 200.0;\nreturn uv;')
        cuv.set_editor_property('output_type', unreal.CustomMaterialOutputType.CMOT_FLOAT2)
        ins = []
        for nm in ('P', 'Nw'):
            ci = unreal.CustomInput()
            ci.set_editor_property('input_name', nm)
            ins.append(ci)
        cuv.set_editor_property('inputs', ins)
        mel.connect_material_expressions(wp, '', cuv, 'P')
        mel.connect_material_expressions(wn, '', cuv, 'Nw')
        PUTZ_UV[:] = [cuv, putz]
        tb = ausdruck(m, unreal.MaterialExpressionTextureSample, -800, 600, texture=putz['B'])
        mel.connect_material_expressions(cuv, '', tb, 'UVs')
        tn = ausdruck(m, unreal.MaterialExpressionTextureSample, -800, 850, texture=putz['N'],
                      sampler_type=unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL)
        mel.connect_material_expressions(cuv, '', tn, 'UVs')
        cf = ausdruck(m, unreal.MaterialExpressionCustom, -400, 600)
        cf.set_editor_property('code', 'float g = dot(B, float3(0.3, 0.59, 0.11));\n'
                                       'return Farbe * lerp(1, g / 0.5, 0.45);')
        cf.set_editor_property('output_type', unreal.CustomMaterialOutputType.CMOT_FLOAT3)
        ins = []
        for nm in ('B', 'Farbe'):
            ci = unreal.CustomInput()
            ci.set_editor_property('input_name', nm)
            ins.append(ci)
        cf.set_editor_property('inputs', ins)
        mel.connect_material_expressions(tb, 'RGB', cf, 'B')
        mel.connect_material_expressions(m2, '', cf, 'Farbe')
        mel.connect_material_property(cf, '', unreal.MaterialProperty.MP_BASE_COLOR)
        cn = ausdruck(m, unreal.MaterialExpressionCustom, -400, 850)
        cn.set_editor_property('code', 'return normalize(float3(N.xy * 0.8, N.z));')
        cn.set_editor_property('output_type', unreal.CustomMaterialOutputType.CMOT_FLOAT3)
        ci = unreal.CustomInput()
        ci.set_editor_property('input_name', 'N')
        cn.set_editor_property('inputs', [ci])
        mel.connect_material_expressions(tn, 'RGB', cn, 'N')
        mel.connect_material_property(cn, '', unreal.MaterialProperty.MP_NORMAL)
    else:
        mel.connect_material_property(m2, '', unreal.MaterialProperty.MP_BASE_COLOR)
    mel.connect_material_property(r, '', unreal.MaterialProperty.MP_ROUGHNESS)
    mel.recompile_material(m)
    return m


def material_fassade(name, farbe, rauheit):
    return fassade_aufbauen(neues_material(name), farbe, rauheit)


def asphalt_satz():
    """Fab 'Asphalt Road' (Quixel, frei), falls vorhanden; sonst Wegestein dunkel getoent"""
    reg = unreal.AssetRegistryHelpers.get_asset_registry()
    gefunden = {}
    for a in reg.get_assets_by_path('/Game', recursive=True):
        n = str(a.asset_name).lower()
        if 'asphalt_road' in str(a.package_path).lower() or n.startswith('t_asphalt_road') or 'tiggcjdo' in n:
            if str(a.asset_class_path.asset_name) == 'Texture2D':
                if n.endswith(('basecolor', '_b', 'albedo', '_d', 'diffuse')):
                    gefunden['B'] = a
                elif 'normal' in n or n.endswith('_n'):
                    gefunden['N'] = a
                elif n.endswith(('orm', 'occlusionroughnessmetallic', '_arm')):
                    gefunden['ORM'] = a
    if len(gefunden) == 3:
        log('Asphalt aus Fab:', [str(v.package_name) for v in gefunden.values()])
        return {k: unreal.load_asset(str(v.package_name)) for k, v in gefunden.items()}, (1, 1, 1)
    log('Asphalt aus Fab nicht gefunden, nutze Ersatz')
    return satz('uh3mdasn'), (0.22, 0.22, 0.23)


def materialien():
    maske = unreal.load_asset(f'{TEX}/T_Boden_B')
    ortho_c = unreal.load_asset(f'{TEX}/T_Luftbild_C')
    asphalt, ton = asphalt_satz()
    mats = {
        'M_Asphalt': material_boden('M_Hameln_Asphalt', asphalt, 4.0, ton),
        'M_Bordstein': material_boden('M_Hameln_Bordstein', satz('uh3mdasn'), 1.0),
        'M_Gehwegpflaster': material_boden('M_Hameln_Gehweg', satz('ucknaawew'), 1.5, (0.75, 0.72, 0.72)),
        'M_Betonpflaster': material_boden('M_Hameln_Wege', satz('uh3mdasn'), 2.0),
        'M_Gelaende_B': material_gelaende_b(maske),
        'M_Gelaende_C': material_luftbild('M_Hameln_Kulisse', ortho_c, 2000.0),
        'M_Fassade': material_fassade('M_Hameln_Fassade', (0.50, 0.46, 0.41), 0.9),
        'M_Dach': material_einfarbig('M_Hameln_Dach', (0.22, 0.07, 0.04), 0.7),
        'M_Gebaeudesockel': material_einfarbig('M_Hameln_Sockel', (0.25, 0.25, 0.25), 0.9),
        'M_Bestand_Fassade': material_fassade('M_Hameln_Bestand_Fassade', (0.58, 0.56, 0.52), 0.85),
        'M_Bestand_Dach': material_einfarbig('M_Hameln_Bestand_Dach', (0.06, 0.06, 0.07), 0.6),
    }
    return mats


def materialien_zuweisen(netz, mats):
    for sm in netz.values():
        slots = sm.get_editor_property('static_materials')
        for i, s in enumerate(slots):
            basis = str(s.get_editor_property('material_slot_name')).split('.')[0]
            ziel = mats.get(basis)
            if ziel is None and s.get_editor_property('material_interface'):
                basis = s.get_editor_property('material_interface').get_name().split('.')[0]
                ziel = mats.get(basis)
            if ziel:
                sm.set_material(i, ziel)
            else:
                log('ohne Material:', sm.get_name(), basis)


# ----------------------------------------------------------------------------- Karte
BAUM_ZIEL = '/Game/Hameln/Baeume'


def baeume_statisch():
    """Megaplants-Skelettbaeume in statische Nanite-Netze umwandeln (627 animierte Skelettnetze
    sind fuer den Stream zu teuer). Wind entfaellt dafuer. Vorhandene Ergebnisse bleiben."""
    reg = unreal.AssetRegistryHelpers.get_asset_registry()
    au = unreal.GeometryScript_AssetUtils
    for a in reg.get_assets_by_path('/Game/Megaplant_Library', recursive=True):
        name = str(a.asset_name)
        if str(a.asset_class_path.asset_name) != 'SkeletalMesh' or not name.startswith('Tree_'):
            continue
        ziel = f'{BAUM_ZIEL}/SM_{name}'
        if eal.does_asset_exist(ziel):
            continue
        sk = unreal.load_asset(str(a.package_name))
        dm = unreal.DynamicMesh()
        opt = unreal.GeometryScriptCopyMeshFromAssetOptions()
        lod = unreal.GeometryScriptMeshReadLOD()
        dm, erg = au.copy_mesh_from_skeletal_mesh(sk, dm, opt, lod)
        if erg != unreal.GeometryScriptOutcomePins.SUCCESS:
            log('Umwandlung fehlgeschlagen:', name)
            continue
        no = unreal.GeometryScriptCreateNewStaticMeshAssetOptions()
        no.enable_nanite = True
        no.enable_collision = False
        no.enable_recompute_normals = False
        no.enable_recompute_tangents = False
        sm, erg = unreal.GeometryScript_NewAssetUtils.create_new_static_mesh_asset_from_mesh(dm, ziel, no)
        if erg != unreal.GeometryScriptOutcomePins.SUCCESS or sm is None:
            log('Statisches Netz nicht angelegt:', name)
            continue
        mats = au.get_material_list_from_skeletal_mesh(sk)
        mats = mats[0] if isinstance(mats, tuple) else mats
        sm.set_editor_property('static_materials', [unreal.StaticMaterial(material_interface=m, material_slot_name=f'Slot{i}') for i, m in enumerate(mats)])
        try:
            ns = sm.get_editor_property('nanite_settings')
            ns.set_editor_property('enabled', True)
            try:
                ns.set_editor_property('shape_preservation', unreal.NaniteShapePreservation.PRESERVE_AREA)
            except Exception:
                pass
            sm.set_editor_property('nanite_settings', ns)
        except Exception as e:
            log('Nanite-Einstellung', name, e)
        eal.save_asset(ziel, only_if_is_dirty=False)
        log(f'Baum statisch: {name} ({dm.get_triangle_count()} Dreiecke)')


def baumarten():
    """Megaplants-Baeume (Fab, frei, Nanite-Skelettnetze mit Wind): alle Varianten Tree_*_A..D
    Rueckgabe: Liste (Netz, Hoehe cm, Art, ist_skelett)"""
    reg = unreal.AssetRegistryHelpers.get_asset_registry()
    varianten = []
    statisch = os.environ.get('HAMELN_BAUMQUELLE') == 'statisch' and reg.get_assets_by_path(BAUM_ZIEL, recursive=True)
    pfad = BAUM_ZIEL if statisch else '/Game/Megaplant_Library'
    for a in reg.get_assets_by_path(pfad, recursive=True):
        klasse = str(a.asset_class_path.asset_name)
        name = str(a.asset_name)
        if klasse not in ('SkeletalMesh', 'StaticMesh') or not (name.startswith('Tree_') or name.startswith('SM_Tree_')):
            continue
        netz = unreal.load_asset(str(a.package_name))
        h = netz.get_bounds().box_extent.z * 2
        if h < 300:
            continue
        art = name.replace('SM_', '').split('_0')[0] if pfad == BAUM_ZIEL else str(a.package_name).split('/')[3]
        varianten.append((netz, h, art, klasse == 'SkeletalMesh'))
        log(f'Baumvariante {art}/{name}: {h / 100:.1f} m')
    return varianten


def eig(obj, name, wert):
    try:
        obj.set_editor_property(name, wert)
    except Exception as e:
        log('Eigenschaft', name, e)


def ort(x_m, y_m, z_m):
    """lokal (Ost, Nord, Hoehe ueber H0) -> Unreal cm"""
    return unreal.Vector(x_m * 100.0, -y_m * 100.0, z_m * 100.0)


def karte_bauen(netz):
    les = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
    if eal.does_asset_exist(KARTE):
        eal.delete_asset(KARTE)
    if not les.new_level(KARTE):
        raise RuntimeError('Neue Karte konnte nicht angelegt werden: ' + KARTE)
    pfad = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world().get_path_name()
    if not pfad.startswith(KARTE):
        raise RuntimeError('Falsche Karte offen: ' + pfad)
    eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)

    def setzen(klasse, lage=unreal.Vector(0, 0, 0), rot=unreal.Rotator(0, 0, 0), label=None, ordner=None):
        a = eas.spawn_actor_from_class(klasse, lage, rot)
        if label:
            a.set_actor_label(label)
        if ordner:
            a.set_folder_path(ordner)
        return a

    for name, sm in netz.items():
        a = setzen(unreal.StaticMeshActor, label=name, ordner='Quartier' if 'Bestand' not in name else 'Bestand')
        a.static_mesh_component.set_static_mesh(sm)
        a.set_mobility(unreal.ComponentMobility.STATIC)

    # Licht: Sonne, Himmel, Wolken, Nebel, Belichtung
    sonne = setzen(unreal.DirectionalLight, ort(0, 0, 50), unreal.Rotator(0, -38, 200), 'Sonne', 'Licht')
    sk = sonne.get_component_by_class(unreal.DirectionalLightComponent)
    eig(sk, 'intensity', 10.0)
    eig(sk, 'atmosphere_sun_light', True)
    sk.set_mobility(unreal.ComponentMobility.MOVABLE)
    setzen(unreal.SkyAtmosphere, label='Atmosphaere', ordner='Licht')
    himmel = setzen(unreal.SkyLight, ort(0, 0, 60), label='Himmelslicht', ordner='Licht')
    hk = himmel.get_component_by_class(unreal.SkyLightComponent)
    eig(hk, 'real_time_capture', True)
    hk.set_mobility(unreal.ComponentMobility.MOVABLE)
    setzen(unreal.VolumetricCloud, label='Wolken', ordner='Licht')
    nebel = setzen(unreal.ExponentialHeightFog, ort(0, 0, 0), label='Dunst', ordner='Licht')
    nk = nebel.get_component_by_class(unreal.ExponentialHeightFogComponent)
    eig(nk, 'fog_density', 0.004)
    eig(nk, 'enable_volumetric_fog', False)
    pp = setzen(unreal.PostProcessVolume, label='Bildeinstellungen', ordner='Licht')
    pp.set_editor_property('unbound', True)
    s = pp.get_editor_property('settings')
    for k, v in (('override_motion_blur_amount', True), ('motion_blur_amount', 0.0),
                 ('override_scene_fringe_intensity', True), ('scene_fringe_intensity', 0.0),
                 ('override_film_grain_intensity', True), ('film_grain_intensity', 0.0),
                 ('override_auto_exposure_method', True),
                 ('auto_exposure_method', unreal.AutoExposureMethod.AEM_HISTOGRAM),
                 ('override_auto_exposure_bias', True), ('auto_exposure_bias', 0.5)):
        try:
            s.set_editor_property(k, v)
        except Exception as e:
            log('Nachbearbeitung', k, e)
    pp.set_editor_property('settings', s)

    # Sonnenstand Hameln (SunPosition-Plugin), falls verfuegbar
    bp = unreal.load_class(None, '/SunPosition/BP_SunPosition.BP_SunPosition_C')
    sp = eas.spawn_actor_from_class(bp, unreal.Vector(0, 0, 0)) if bp else None
    if sp is None:
        log('Sonnenstand-Blueprint nicht verfuegbar, Sonne bleibt fest')
    else:
        sp.set_actor_label('Sonnenstand_Hameln')
        sp.set_folder_path('Licht')
        for k, v in (('Latitude', 52.12), ('Longitude', 9.34), ('TimeZone', 1.0), ('Month', 6), ('Day', 21),
                     ('SolarTime', 15.0), ('NorthOffset', 90.0), ('bIsDaylightSavingTime', True)):
            try:
                sp.set_editor_property(k, v)
            except Exception:
                pass
        try:
            sp.set_editor_property('DirectionalLight', sonne)
        except Exception:
            pass

    # Startpunkt: Gehweg Reherweg vor Hausnummer 22, Blick nach Osten auf das Grundstueck
    setzen(unreal.PlayerStart, ort(-26.5, 14.0, 1.2), unreal.Rotator(0, 0, -60), 'Start_Reherweg', 'Begehung')
    # Figur aus dem Gartenrundgang (Gehen, Rennen, Ducken, Knien, Liegen, Springen), uebernimmt Spieler 0
    figur = unreal.load_class(None, '/Game/Scheessel_Garten/Spielsteuerung/BP_Gartenfigur.BP_Gartenfigur_C')
    if figur:
        f = setzen(figur, ort(-26.5, 14.0, 1.2), unreal.Rotator(0, 0, -60), 'Begehungsfigur', 'Begehung')
        eig(f, 'auto_possess_player', unreal.AutoReceiveInput.PLAYER0)
    else:
        log('BP_Gartenfigur nicht gefunden')

    # Baeume aus DOM1 - DGM1
    varianten = baumarten()
    if varianten:
        rnd = random.Random(22)
        n = 0
        with open(os.path.join(AUF, 'baeume.csv'), encoding='utf-8') as fh:
            grenze = int(os.environ.get('HAMELN_BAEUME', '100000'))
            # naechste Baeume zum Grundstueck zuerst; Radius begrenzt die Last im Stream
            radius = float(os.environ.get('HAMELN_BAUMRADIUS', '1e9'))
            zeilen = sorted(csv.DictReader(fh), key=lambda r: math.hypot(float(r['x_m']) - 8, float(r['y_m']) + 20))
            zeilen = [r for r in zeilen if math.hypot(float(r['x_m']) - 8, float(r['y_m']) + 20) <= radius]
            for r in zeilen:
                if n >= grenze:
                    break
                h = float(r['hoehe_m']) * 100.0
                x, y = float(r['x_m']), float(r['y_m'])
                # Varianten, die ohne starke Skalierung passen; Birke nur bei kleineren Baeumen
                kand = [v for v in varianten if 0.6 <= h / v[1] <= 1.4 and not ('Birch' in v[2] and h > 1800)]
                if not kand:
                    kand = sorted(varianten, key=lambda v: abs(math.log(h / v[1])))[:2]
                netz, mh, art, skelett = rnd.choice(kand)
                sk_ = max(0.35, min(2.0, h / mh)) * rnd.uniform(0.95, 1.05)
                lage = ort(x, y, float(r['boden_m_nhn']) - H0 - 0.1)
                rot = unreal.Rotator(0, 0, rnd.uniform(0, 360))
                if skelett:
                    a = setzen(unreal.SkeletalMeshActor, lage, rot, f'Baum_{n:03d}', 'Vegetation/Baeume')
                    a.skeletal_mesh_component.set_skeletal_mesh_asset(netz)
                    eig(a.skeletal_mesh_component, 'visible_in_ray_tracing', False)
                    # Wind/Bewegung nur nahe am Grundstueck; sonst Geruest einfrieren
                    if math.hypot(x - 8, y + 20) > float(os.environ.get('HAMELN_WINDRADIUS', '100')):
                        c = a.skeletal_mesh_component
                        c.set_component_tick_enabled(False)
                        eig(c, 'no_skeleton_update', True)
                        eig(c, 'pause_anims', True)
                        a.set_actor_tick_enabled(False)
                else:
                    a = setzen(unreal.StaticMeshActor, lage, rot, f'Baum_{n:03d}', 'Vegetation/Baeume')
                    a.static_mesh_component.set_static_mesh(netz)
                a.set_actor_scale3d(unreal.Vector(sk_, sk_, sk_))
                n += 1
        log(f'{n} Baeume gesetzt')
    else:
        log('Keine Megaplants-Baeume im Projekt gefunden: Baeume ausgelassen')

    # Spielmodus wie im Gartenrundgang (Figur mit Gehen, Rennen, Ducken, Liegen, Springen)
    welt = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    ws = welt.get_world_settings()
    gm = unreal.load_class(None, '/Game/Scheessel_Garten/Begehung/BP_Gartenbegehung.BP_Gartenbegehung_C')
    if gm:
        ws.set_editor_property('default_game_mode', gm)
    les.save_current_level()
    log('Karte gespeichert:', KARTE)


def karte_aus_bestand():
    netz = {}
    for p in eal.list_assets(GEOM, recursive=False):
        a = unreal.load_asset(p)
        if isinstance(a, unreal.StaticMesh):
            netz[a.get_name()[3:]] = a
    karte_bauen(netz)


def main():
    if os.environ.get('HAMELN_SCHRITT') == 'baeume':
        baeume_statisch()
        log('Fertig')
        return
    if os.environ.get('HAMELN_SCHRITT') == 'karte':
        karte_aus_bestand()
        log('Fertig')
        unreal.SystemLibrary.quit_editor()
        return
    importieren(os.path.join(AUF, 'boden_B.png'), TEX, 'T_Boden_B', textur=True, srgb=False, maske=True)
    importieren(os.path.join(AUF, 'ortho_C.jpg'), TEX, 'T_Luftbild_C', textur=True)
    importieren(os.path.join(AUF, 'ortho_B.jpg'), TEX, 'T_Luftbild_B_Kontrolle', textur=True)
    netz = meshes_importieren()
    mats = materialien()
    materialien_zuweisen(netz, mats)
    eal.save_directory(WURZEL, only_if_is_dirty=False, recursive=True)
    baeume_statisch()
    karte_bauen(netz)
    eal.save_directory(WURZEL, only_if_is_dirty=True, recursive=True)
    log('Fertig')


main()
