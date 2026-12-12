"""Schritt 6: trassierten Reherweg (Schritt 5) in die Unreal-Karte bringen, ohne die Karte neu zu bauen.

Aufruf:  UnrealEditor-Cmd.exe Entwurfsbegehung.uproject -run=pythonscript -script=.../06_strassenraum_unreal.py

- importiert die geaenderten FBX (Gelaende B, alte Strassenflaechen) und die neuen (Strassenraum, Leuchte, Schacht)
- baut die Belagsmaterialien prozedural in echter Steingroesse, ausgerichtet an der Strassenachse
  (UV aus Schritt 5: u = Meter entlang, v = Meter quer), mit Fugen, Fasen, Steinvariation und Feinstruktur
- setzt Strassenbaeume, Leuchten, Schachtdeckel, Grashalme und Heckenblaetter, verlegt den Startpunkt
"""
import json
import math
import os

import unreal

HIER = os.path.dirname(os.path.abspath(__file__))
_src = open(os.path.join(HIER, '04_unreal_aufbauen.py'), encoding='utf-8').read().rsplit('\nmain()', 1)[0]
P4 = {'__name__': 'p4', '__file__': os.path.join(HIER, '04_unreal_aufbauen.py')}
exec(compile(_src, P4['__file__'], 'exec'), P4)
log, importieren, ausdruck, mel, eal = P4['log'], P4['importieren'], P4['ausdruck'], P4['mel'], P4['eal']
GEOM, MAT, EXPORT, AUF, KARTE = P4['GEOM'], P4['MAT'], P4['EXPORT'], P4['AUF'], P4['KARTE']
SR = json.load(open(os.path.join(AUF, 'meshes', 'strassenraum_reherweg.json')))
at = unreal.AssetToolsHelpers.get_asset_tools()
# Zusatzschritte aus der Feature-Liste, einzeln zuschaltbar, damit jeder fuer sich gemessen werden kann:
# Zuschaltbare Teile; Standard: alle an. Gemessen wird zur Laufzeit ueber Actor-Tags 'feat_<gruppe>'
# (Messwerkzeug blendet je Gruppe aus und wieder ein). SR_ZUSATZ=keine schaltet alle ab.
# Randnebel aus: die Volumes reichen in die Strasse (weisse Wand ab 30 m in f3)
ZUSATZ = set(filter(None, os.environ.get('SR_ZUSATZ', 'decals,kollision').split(',')))

FEAT_ORDNER = {'Strassenraum/Decals': 'decals', 'Strassenraum/Nebel': 'randnebel', 'Strassenraum/Gras': 'gras',
               'Strassenraum/Hecke': 'hecke', 'Strassenraum/GrasNanite': 'gras_nanite', 'Strassenraum/HeckeNanite': 'hecke_nanite', 'Strassenraum/Autos': 'autos', 'Strassenraum/Baeume': 'strassenbaeume',
               'Strassenraum/Ausstattung': 'ausstattung', 'Quartier/Fassaden': 'fassaden', 'Bestand': 'bestand',
               'Vegetation/Baeume': 'megaplants'}


def feat_tags(eas):
    """Jedem Actor eines Bausteins ein Tag 'feat_<gruppe>' geben (im Spiel lesbar, Ordner nicht)"""
    n = {}
    for a in eas.get_all_level_actors():
        f = str(a.get_folder_path())
        g = next((v for k, v in FEAT_ORDNER.items() if f == k or f.startswith(k + '/')), None)
        if g:
            t = [x for x in a.tags if not str(x).startswith('feat_')] + [unreal.Name('feat_' + g)]
            a.tags = t
            n[g] = n.get(g, 0) + 1
    log('Feature-Tags', n)
    # Bestandsaufnahme fuer die Soll-Ist-Pruefung: Nanite je Mesh, Instanzzahlen je Baustein
    nan, inst = {}, {}
    for a in eas.get_all_level_actors():
        g = next((str(t)[5:] for t in a.tags if str(t).startswith('feat_')), None)
        if not g:
            continue
        for c in a.get_components_by_class(unreal.StaticMeshComponent):
            sm = c.get_editor_property('static_mesh')
            if sm:
                nan[sm.get_name()] = bool(sm.get_editor_property('nanite_settings').get_editor_property('enabled'))
            k = '%s/%s' % (g, a.get_actor_label())
            if isinstance(c, unreal.InstancedStaticMeshComponent):
                inst[k] = c.get_instance_count()
        for c in a.get_components_by_class(unreal.SkinnedMeshComponent):
            nan.setdefault('Skelett:' + g, True)
    log('NANITE', sorted(nan.items()))
    log('INSTANZEN', sorted(inst.items()))


def U(x, y, z):
    return unreal.Vector(x * 100.0, -y * 100.0, z * 100.0)


# ----------------------------------------------------------------------------- Meshes
def meshes():
    netz = {}
    for n in ('gelaende_B', 'fahrbahn', 'bordstein', 'gehweg', 'wege', 'strassenraum_reherweg', 'leuchte', 'schacht'):
        pfade = importieren(os.path.join(EXPORT, n + '.fbx'), GEOM, 'SM_' + n)
        sm = next((unreal.load_asset(p) for p in pfade if isinstance(unreal.load_asset(p), unreal.StaticMesh)), None)
        if sm is None:
            log('Import fehlgeschlagen', n, pfade)
            continue
        ns = sm.get_editor_property('nanite_settings')
        ns.set_editor_property('enabled', n not in ('leuchte', 'schacht'))
        ns.set_editor_property('keep_percent_triangles', 1.0)
        ns.set_editor_property('fallback_target', unreal.NaniteFallbackTarget.PERCENT_TRIANGLES)
        ns.set_editor_property('fallback_percent_triangles', 1.0)
        sm.set_editor_property('nanite_settings', ns)
        bs = sm.get_editor_property('body_setup')
        if bs:
            bs.set_editor_property('collision_trace_flag', unreal.CollisionTraceFlag.CTF_USE_COMPLEX_AS_SIMPLE)
        netz[n] = sm
    return netz


# ----------------------------------------------------------------------------- Materialien
def material(name):
    pfad = f'{MAT}/{name}'
    if eal.does_asset_exist(pfad):
        m = unreal.load_asset(pfad)
        mel.delete_all_material_expressions(m)
        m.set_editor_property('use_material_attributes', False)
    else:
        m = at.create_asset(name, MAT, unreal.Material, unreal.MaterialFactoryNew())
    for fl in ('used_with_nanite', 'used_with_static_lighting', 'used_with_instanced_static_meshes'):
        try:
            m.set_editor_property(fl, True)
        except Exception:
            pass
    return m


def custom(m, code, eingaenge, x, y, typ=unreal.CustomMaterialOutputType.CMOT_FLOAT4):
    c = ausdruck(m, unreal.MaterialExpressionCustom, x, y)
    c.set_editor_property('code', code)
    c.set_editor_property('output_type', typ)
    ins = []
    for name in eingaenge:
        ci = unreal.CustomInput()
        ci.set_editor_property('input_name', name)
        ins.append(ci)
    c.set_editor_property('inputs', ins)
    return c


def verbinden(quelle, ziel, eingang, ausgang=''):
    if not mel.connect_material_expressions(quelle, ausgang, ziel, eingang):
        log('Verbindung fehlgeschlagen', eingang)


def konst(m, wert, x, y):
    if isinstance(wert, (tuple, list)):
        if len(wert) == 2:
            return ausdruck(m, unreal.MaterialExpressionConstant2Vector, x, y, r=wert[0], g=wert[1])
        return ausdruck(m, unreal.MaterialExpressionConstant3Vector, x, y, constant=unreal.LinearColor(*wert, 1))
    return ausdruck(m, unreal.MaterialExpressionConstant, x, y, r=wert)


# Verband: Laeufer in u, Reihen in v; liefert (Zufall je Stein, Fuge 0..1, Fase nx, ny)
CODE_VERBAND = r'''
float2 p = UV * float2(1, -1);
float row = floor(p.y / G.y);
float off = frac(row * V) * G.x;
float jit = (frac(sin(row * 17.13) * 4375.85) - 0.5) * J * G.x;
float qx = p.x + off + jit;
float col = floor(qx / G.x);
float2 f = float2(qx - col * G.x, p.y - row * G.y);
float2 d2 = min(f, G - f);
float e = min(d2.x, d2.y);
float hf = F * 0.5;
float fuge = 1 - smoothstep(hf, hf + 0.0015, e);
float h = frac(sin(dot(float2(col, row), float2(12.9898, 78.233))) * 43758.5453);
float bx = (f.x < G.x * 0.5 ? -1 : 1) * (1 - saturate((d2.x - hf) / B));
float by = (f.y < G.y * 0.5 ? -1 : 1) * (1 - saturate((d2.y - hf) / B));
bx *= step(hf, d2.x); by *= step(hf, d2.y);
return float4(h, fuge, bx, -by);
'''

# Farbe und Normale aus Verband, Feinstruktur (Detailtextur) und Weltrauschen
CODE_OBERFL = r'''
float h = Vb.x; float fuge = Vb.y;
float ton = lerp(1 - Var, 1 + Var, h) * lerp(0.92, 1.06, Mak);
float g = dot(Det.rgb, float3(0.3, 0.59, 0.11));
float3 stein = Farbe * ton * lerp(1, g / 0.35, Kor);
float3 c = lerp(stein, FugFarbe * lerp(0.8, 1.2, Mak), fuge);
return c;
'''
CODE_NORMAL = r'''
float2 b = Vb.zw * S;
float2 dn = (DetN.xy) * Kor;
float3 n = normalize(float3(b + dn * (1 - Vb.y), 1));
return n;
'''


def belag(name, groesse, fuge, versatz, farbe, var, fugfarbe, rauh, fase=0.006, korn=0.6, jitter=0.0,
          detail='asphalt', detail_m=0.6, aufhellen=1.0, hub_cm=0.0):
    m = material(name)
    uv = ausdruck(m, unreal.MaterialExpressionTextureCoordinate, -1600, 0)
    vb = custom(m, CODE_VERBAND, ['UV', 'G', 'F', 'V', 'B', 'J'], -1200, 0)
    verbinden(uv, vb, 'UV')
    verbinden(konst(m, groesse, -1400, 100), vb, 'G')
    verbinden(konst(m, fuge, -1400, 200), vb, 'F')
    verbinden(konst(m, versatz, -1400, 260), vb, 'V')
    verbinden(konst(m, fase, -1400, 320), vb, 'B')
    verbinden(konst(m, jitter, -1400, 380), vb, 'J')
    # Detailtexturen (Feinkoernung) im Steinraster
    tset = DETAIL[detail]
    duv = ausdruck(m, unreal.MaterialExpressionMultiply, -1400, 500)
    verbinden(uv, duv, 'A')
    verbinden(konst(m, 1.0 / detail_m, -1600, 560), duv, 'B')
    det = ausdruck(m, unreal.MaterialExpressionTextureSample, -1100, 500, texture=tset['B'])
    verbinden(duv, det, 'UVs')
    detn = ausdruck(m, unreal.MaterialExpressionTextureSample, -1100, 750, texture=tset['N'],
                    sampler_type=unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL)
    verbinden(duv, detn, 'UVs')
    mak = ausdruck(m, unreal.MaterialExpressionNoise, -1100, 1000, scale=0.004, levels=3, output_min=0, output_max=1, quality=1)
    of = custom(m, CODE_OBERFL, ['Vb', 'Det', 'Mak', 'Farbe', 'FugFarbe', 'Var', 'Kor'], -700, 0,
                unreal.CustomMaterialOutputType.CMOT_FLOAT3)
    verbinden(vb, of, 'Vb')
    verbinden(det, of, 'Det')
    verbinden(mak, of, 'Mak')
    verbinden(konst(m, tuple(c * aufhellen for c in farbe), -900, 200), of, 'Farbe')
    verbinden(konst(m, fugfarbe, -900, 260), of, 'FugFarbe')
    verbinden(konst(m, var, -900, 320), of, 'Var')
    verbinden(konst(m, korn, -900, 380), of, 'Kor')
    mel.connect_material_property(of, '', unreal.MaterialProperty.MP_BASE_COLOR)
    nm = custom(m, CODE_NORMAL, ['Vb', 'DetN', 'S', 'Kor'], -700, 400, unreal.CustomMaterialOutputType.CMOT_FLOAT3)
    verbinden(vb, nm, 'Vb')
    verbinden(detn, nm, 'DetN')
    verbinden(konst(m, 0.55, -900, 500), nm, 'S')
    verbinden(konst(m, korn, -900, 560), nm, 'Kor')
    mel.connect_material_property(nm, '', unreal.MaterialProperty.MP_NORMAL)
    # Rauheit: Fuge rauer, Steine variieren
    r = custom(m, 'return lerp(R + (Vb.x - 0.5) * 0.08, 0.97, Vb.y);', ['Vb', 'R'], -700, 700,
               unreal.CustomMaterialOutputType.CMOT_FLOAT1)
    verbinden(vb, r, 'Vb')
    verbinden(konst(m, rauh, -900, 760), r, 'R')
    mel.connect_material_property(r, '', unreal.MaterialProperty.MP_ROUGHNESS)
    ao = custom(m, 'return 1 - 0.65 * Vb.y;', ['Vb'], -700, 850, unreal.CustomMaterialOutputType.CMOT_FLOAT1)
    verbinden(vb, ao, 'Vb')
    mel.connect_material_property(ao, '', unreal.MaterialProperty.MP_AMBIENT_OCCLUSION)
    if hub_cm:
        # echte Tiefe aus dem Steinraster: Fugen und Fasen sinken ein, Korn der Detailtextur rauht die Steinoberflaeche
        hk = custom(m, 'return saturate(1 - Vb.y) * (0.88 + 0.12 * dot(D, float3(0.3, 0.59, 0.11)) / 0.5);',
                    ['Vb', 'D'], -700, 1000, unreal.CustomMaterialOutputType.CMOT_FLOAT1)
        verbinden(vb, hk, 'Vb')
        verbinden(det, hk, 'D', 'RGB')
        tiefe(m, None, hk, hub_cm, kanal='')
    mel.recompile_material(m)
    unreal.EditorAssetLibrary.save_loaded_asset(m, False)
    return m


def asphalt_mat():
    """Fab-Asphalt in Strassenrichtung, 3-m-Kachel, mit Fahrspuren, Flickstellen und Schmutz an der Rinne"""
    m = material('M_SR_Asphalt')
    uv = ausdruck(m, unreal.MaterialExpressionTextureCoordinate, -1600, 0)
    t = ausdruck(m, unreal.MaterialExpressionMultiply, -1400, 0)
    verbinden(uv, t, 'A')
    verbinden(konst(m, 1 / 3.0, -1600, 100), t, 'B')
    s = DETAIL['asphalt']
    b = ausdruck(m, unreal.MaterialExpressionTextureSample, -1100, 0, texture=s['B'])
    n = ausdruck(m, unreal.MaterialExpressionTextureSample, -1100, 250, texture=s['N'],
                 sampler_type=unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL)
    o = ausdruck(m, unreal.MaterialExpressionTextureSample, -1100, 500, texture=s['ORM'],
                 sampler_type=unreal.MaterialSamplerType.SAMPLERTYPE_MASKS)
    for e in (b, n, o):
        verbinden(t, e, 'UVs')
    mak = ausdruck(m, unreal.MaterialExpressionNoise, -1100, 750, scale=0.002, levels=4, output_min=0, output_max=1, quality=1)
    code = r'''
float v = abs(UV.y);
float spur = 1 - 0.07 * exp(-pow((v - 1.35) / 0.35, 2));      // Fahrspuren etwas heller/glatter
float rand = lerp(0.82, 1.0, saturate((2.9 - v) / 0.5));     // Schmutz an der Rinne
float flick = step(0.72, Mak) * 0.10;                          // Flickstellen dunkler
float3 c = B.rgb * Ton * spur * rand * (1 - flick) * lerp(0.94, 1.05, Mak);
return c;
'''
    c = custom(m, code, ['UV', 'B', 'Mak', 'Ton'], -700, 0, unreal.CustomMaterialOutputType.CMOT_FLOAT3)
    verbinden(uv, c, 'UV')
    verbinden(b, c, 'B')
    verbinden(mak, c, 'Mak')
    verbinden(konst(m, (0.70, 0.70, 0.72), -900, 100), c, 'Ton')
    mel.connect_material_property(c, '', unreal.MaterialProperty.MP_BASE_COLOR)
    mel.connect_material_property(n, 'RGB', unreal.MaterialProperty.MP_NORMAL)
    r = custom(m, 'return saturate(O.g * lerp(1.0, 0.9, exp(-pow((abs(UV.y) - 1.35) / 0.35, 2))));', ['O', 'UV'],
               -700, 400, unreal.CustomMaterialOutputType.CMOT_FLOAT1)
    verbinden(o, r, 'O')
    verbinden(uv, r, 'UV')
    mel.connect_material_property(r, '', unreal.MaterialProperty.MP_ROUGHNESS)
    mel.connect_material_property(o, 'R', unreal.MaterialProperty.MP_AMBIENT_OCCLUSION)
    hs = (fab_satz('tiggcjdo') or {}).get('H')
    tiefe(m, t, hs, 1.2)  # Asphalt: ~1 cm Kornrelief
    mel.recompile_material(m)
    unreal.EditorAssetLibrary.save_loaded_asset(m, False)
    return m


def asphaltrand_mat():
    """Ausgefranster Asphaltrand: liegt 4 mm ueber den ersten Rinnensteinen, Kante per Rauschmaske
    unregelmaessig ausgebrochen (Maskenmaterial, Nanite-tauglich)"""
    m = material('M_SR_AsphaltRand')
    m.set_editor_property('blend_mode', unreal.BlendMode.BLEND_MASKED)
    uv = ausdruck(m, unreal.MaterialExpressionTextureCoordinate, -1600, 0)
    t = ausdruck(m, unreal.MaterialExpressionMultiply, -1400, 0)
    verbinden(uv, t, 'A')
    verbinden(konst(m, 1 / 3.0, -1600, 100), t, 'B')
    s = DETAIL['asphalt']
    b = ausdruck(m, unreal.MaterialExpressionTextureSample, -1100, 0, texture=s['B'])
    n = ausdruck(m, unreal.MaterialExpressionTextureSample, -1100, 250, texture=s['N'],
                 sampler_type=unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL)
    o = ausdruck(m, unreal.MaterialExpressionTextureSample, -1100, 500, texture=s['ORM'],
                 sampler_type=unreal.MaterialSamplerType.SAMPLERTYPE_MASKS)
    for e in (b, n, o):
        verbinden(t, e, 'UVs')
    grob = ausdruck(m, unreal.MaterialExpressionNoise, -1100, 750, scale=0.012, levels=3, output_min=0, output_max=1, quality=1)
    fein = ausdruck(m, unreal.MaterialExpressionNoise, -1100, 900, scale=0.12, levels=2, output_min=0, output_max=1, quality=1)
    mk = custom(m, 'float g = abs(UV.y); float kante = 2.86 + 0.17 * G + 0.05 * (F - 0.5);\n'
                   'return g < kante ? 1 : 0;', ['UV', 'G', 'F'], -700, 700, unreal.CustomMaterialOutputType.CMOT_FLOAT1)
    verbinden(uv, mk, 'UV')
    verbinden(grob, mk, 'G')
    verbinden(fein, mk, 'F')
    mel.connect_material_property(mk, '', unreal.MaterialProperty.MP_OPACITY_MASK)
    c = custom(m, 'float g = abs(UV.y); return B.rgb * Ton * lerp(0.80, 0.95, saturate((3.0 - g) / 0.25));',
               ['UV', 'B', 'Ton'], -700, 0, unreal.CustomMaterialOutputType.CMOT_FLOAT3)
    verbinden(uv, c, 'UV')
    verbinden(b, c, 'B')
    verbinden(konst(m, (0.70, 0.70, 0.72), -900, 100), c, 'Ton')
    mel.connect_material_property(c, '', unreal.MaterialProperty.MP_BASE_COLOR)
    mel.connect_material_property(n, 'RGB', unreal.MaterialProperty.MP_NORMAL)
    mel.connect_material_property(o, 'G', unreal.MaterialProperty.MP_ROUGHNESS)
    mel.recompile_material(m)
    unreal.EditorAssetLibrary.save_loaded_asset(m, False)
    return m


def boden_mat(name, rasen_anteil, ton):
    """Boden unter den Grashalmen: Rasen/Erde-Mischung aus Quixel, weltbezogen 2 m"""
    m = material(name)
    wuv = P4['welt_uv'](m, 'Kachel_cm', 2.0, -1400, 0)
    ra = P4['textursatz'](m, 'Rasen_', wuv, -1100, 0, P4['satz']('tkynejer'))
    er = P4['textursatz'](m, 'Erde_', wuv, -1100, 800, P4['satz']('omsvgjp0'))
    mak = ausdruck(m, unreal.MaterialExpressionNoise, -1100, 1600, scale=0.03, levels=3, output_min=0, output_max=1, quality=1)
    code = 'float a = saturate((Mak - (1 - A)) * 3 + 0.5); return float4(lerp(E.rgb, R.rgb, a) * T, a);'
    c = custom(m, code, ['R', 'E', 'Mak', 'A', 'T'], -600, 0)
    verbinden(ra[0], c, 'R')
    verbinden(er[0], c, 'E')
    verbinden(mak, c, 'Mak')
    verbinden(konst(m, rasen_anteil, -800, 100), c, 'A')
    verbinden(konst(m, ton, -800, 160), c, 'T')
    msk = ausdruck(m, unreal.MaterialExpressionComponentMask, -400, 0, r=True, g=True, b=True, a=False)
    verbinden(c, msk, '')
    mel.connect_material_property(msk, '', unreal.MaterialProperty.MP_BASE_COLOR)
    nl = ausdruck(m, unreal.MaterialExpressionLinearInterpolate, -400, 300)
    verbinden(er[1], nl, 'A', 'RGB')
    verbinden(ra[1], nl, 'B', 'RGB')
    al = ausdruck(m, unreal.MaterialExpressionComponentMask, -600, 400, r=False, g=False, b=False, a=True)
    verbinden(c, al, '')
    verbinden(al, nl, 'Alpha')
    mel.connect_material_property(nl, '', unreal.MaterialProperty.MP_NORMAL)
    mel.connect_material_property(konst(m, 0.95, -400, 500), '', unreal.MaterialProperty.MP_ROUGHNESS)
    mel.recompile_material(m)
    unreal.EditorAssetLibrary.save_loaded_asset(m, False)
    return m


def einfach(name, farbe, rauh, metall=0.0, emissiv=0.0, zweiseitig=False):
    m = material(name)
    mel.connect_material_property(konst(m, farbe, -400, 0), '', unreal.MaterialProperty.MP_BASE_COLOR)
    mel.connect_material_property(konst(m, rauh, -400, 100), '', unreal.MaterialProperty.MP_ROUGHNESS)
    mel.connect_material_property(konst(m, metall, -400, 200), '', unreal.MaterialProperty.MP_METALLIC)
    if emissiv:
        mel.connect_material_property(konst(m, tuple(c * emissiv for c in farbe), -400, 300), '',
                                      unreal.MaterialProperty.MP_EMISSIVE_COLOR)
    m.set_editor_property('two_sided', zweiseitig)
    mel.recompile_material(m)
    unreal.EditorAssetLibrary.save_loaded_asset(m, False)
    return m


def schacht_mat():
    m = material('M_SR_Schacht')
    uv = ausdruck(m, unreal.MaterialExpressionTextureCoordinate, -1200, 0)
    code = r'''
float2 p = UV - 0.5; float r = length(p) * 2;              // 0 Mitte, ~0.94 Deckelrand
float2 g = frac(p * 22) - 0.5;
float noppe = step(0.28, max(abs(g.x), abs(g.y)));        // Rillen zwischen Noppen
float ring = step(0.80, r) * step(r, 0.86);
float rand = step(0.93, r);
float vert = saturate(noppe + ring);
float3 c = lerp(float3(0.055, 0.05, 0.045), float3(0.03, 0.028, 0.025), vert);
c = lerp(c, float3(0.09, 0.085, 0.08), rand) * lerp(0.85, 1.15, Mak);
return float4(c, vert);
'''
    mak = ausdruck(m, unreal.MaterialExpressionNoise, -1000, 300, scale=0.3, levels=2, output_min=0, output_max=1, quality=1)
    c = custom(m, code, ['UV', 'Mak'], -700, 0)
    verbinden(uv, c, 'UV')
    verbinden(mak, c, 'Mak')
    rgb = ausdruck(m, unreal.MaterialExpressionComponentMask, -450, 0, r=True, g=True, b=True, a=False)
    verbinden(c, rgb, '')
    mel.connect_material_property(rgb, '', unreal.MaterialProperty.MP_BASE_COLOR)
    nrm = custom(m, 'float2 p = frac((UV - 0.5) * 22) - 0.5; float2 b = sign(p) * step(0.22, abs(p)) * step(abs(p), 0.30); '
                    'return normalize(float3(b * 0.6, 1));', ['UV'], -700, 300, unreal.CustomMaterialOutputType.CMOT_FLOAT3)
    verbinden(uv, nrm, 'UV')
    mel.connect_material_property(nrm, '', unreal.MaterialProperty.MP_NORMAL)
    mel.connect_material_property(konst(m, 0.45, -450, 200), '', unreal.MaterialProperty.MP_ROUGHNESS)
    mel.connect_material_property(konst(m, 0.6, -450, 260), '', unreal.MaterialProperty.MP_METALLIC)
    mel.recompile_material(m)
    unreal.EditorAssetLibrary.save_loaded_asset(m, False)
    return m


def tiefe(m, uvquelle, h_tex, hub_cm, mitte=1.0, kanal='R', masken=False):  # nur nach unten: Fugen sinken ein, nichts ragt durch Kanten
    """Echte Tiefe: Nanite-Tessellation verschiebt die Oberflaeche nach der Megascans-Hoehenkarte
    (Projekt: r.Nanite.AllowTessellation/Tessellation = 1; Mesh muss Nanite sein).
    Python kennt den Displacement-Pin nicht direkt, daher laufen alle Kanaele ueber 'Make Material Attributes'."""
    if h_tex is None:
        return False
    try:
        if isinstance(h_tex, unreal.MaterialExpression):  # prozedurale Hoehe (Belag-Raster), schon fertig verdrahtet
            hs = h_tex
        else:
            hs = ausdruck(m, unreal.MaterialExpressionTextureSample, -1100, 1300, texture=h_tex,
                          sampler_type=unreal.MaterialSamplerType.SAMPLERTYPE_MASKS if masken else unreal.MaterialSamplerType.SAMPLERTYPE_ALPHA)
            verbinden(uvquelle, hs, 'UVs')
        mma = ausdruck(m, unreal.MaterialExpressionMakeMaterialAttributes, -250, 300)
        MP = unreal.MaterialProperty
        for prop, pin in ((MP.MP_BASE_COLOR, 'BaseColor'), (MP.MP_NORMAL, 'Normal'), (MP.MP_ROUGHNESS, 'Roughness'),
                          (MP.MP_AMBIENT_OCCLUSION, 'AmbientOcclusion'), (MP.MP_OPACITY_MASK, 'OpacityMask'),
                          (MP.MP_METALLIC, 'Metallic')):
            q = mel.get_material_property_input_node(m, prop)
            if q:
                aus = mel.get_material_property_input_node_output_name(m, prop)
                verbinden(q, mma, pin, aus)
        verbinden(hs, mma, 'Displacement', kanal)
        m.set_editor_property('use_material_attributes', True)
        m.set_editor_property('enable_tessellation', True)
        ds = m.get_editor_property('displacement_scaling')
        ds.set_editor_property('magnitude', hub_cm)
        ds.set_editor_property('center', mitte)
        m.set_editor_property('displacement_scaling', ds)
        mel.connect_material_property(mma, '', MP.MP_MATERIAL_ATTRIBUTES)
        return True
    except Exception as e:
        log('Tessellation nicht gesetzt', m.get_name(), e)
        return False


def fab_satz(kennung):
    """Megascans-Flaeche aus /Game/Fab (B, N, ORM), per Kennung gesucht"""
    reg = unreal.AssetRegistryHelpers.get_asset_registry()
    s = {}
    for a in reg.get_assets_by_path('/Game/Fab/Megascans', recursive=True):
        n = str(a.asset_name)
        if kennung in n and str(a.asset_class_path.asset_name) == 'Texture2D':
            for k in ('B', 'N', 'ORM', 'H'):
                if n.endswith('_' + k):
                    s[k] = unreal.load_asset(str(a.package_name))
    if not all(k in s for k in ('B', 'N', 'ORM')):
        log('Fab-Satz fehlt', kennung, list(s))
        return None
    return s


CODE_FAB = r'''
float2 uv = UV / K;
return float2(uv.x * cos(Dreh) - uv.y * sin(Dreh), uv.x * sin(Dreh) + uv.y * cos(Dreh));
'''


def fab_belag(name, kennung, kachel_m, ton=(1, 1, 1), dreh=0.0, laub=0.0, rauh_mul=1.0, hub_cm=1.5):
    """Megascans-Belag in echter Groesse entlang der Achse (Mesh-UV in Metern), Makrovariation, optional Laub"""
    s = fab_satz(kennung)
    if s is None:
        return None
    m = material(name)
    uv = ausdruck(m, unreal.MaterialExpressionTextureCoordinate, -1600, 0)
    t = custom(m, CODE_FAB, ['UV', 'K', 'Dreh'], -1350, 0, unreal.CustomMaterialOutputType.CMOT_FLOAT2)
    verbinden(uv, t, 'UV')
    verbinden(konst(m, kachel_m, -1550, 100), t, 'K')
    verbinden(konst(m, math.radians(dreh), -1550, 160), t, 'Dreh')
    b = ausdruck(m, unreal.MaterialExpressionTextureSample, -1100, 0, texture=s['B'])
    n = ausdruck(m, unreal.MaterialExpressionTextureSample, -1100, 250, texture=s['N'],
                 sampler_type=unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL)
    o = ausdruck(m, unreal.MaterialExpressionTextureSample, -1100, 500, texture=s['ORM'],
                 sampler_type=unreal.MaterialSamplerType.SAMPLERTYPE_MASKS)
    for e in (b, n, o):
        verbinden(t, e, 'UVs')
    mak = ausdruck(m, unreal.MaterialExpressionNoise, -1100, 750, scale=0.006, levels=4, output_min=0, output_max=1, quality=1)
    lsatz = DETAIL.get('laub')
    if lsatz and laub > 0:
        luv = ausdruck(m, unreal.MaterialExpressionMultiply, -1350, 900)
        verbinden(uv, luv, 'A')
        verbinden(konst(m, 0.5, -1550, 950), luv, 'B')
        lb = ausdruck(m, unreal.MaterialExpressionTextureSample, -1100, 900, texture=lsatz['B'])
        ln = ausdruck(m, unreal.MaterialExpressionTextureSample, -1100, 1150, texture=lsatz['N'],
                      sampler_type=unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL)
        for e in (lb, ln):
            verbinden(luv, e, 'UVs')
        lmk = ausdruck(m, unreal.MaterialExpressionNoise, -1100, 1400, scale=0.006, levels=4, output_min=0, output_max=1, quality=1)
        anteil = laub
    else:
        lb, ln, lmk, anteil = konst(m, (0, 0, 0), -900, 200), konst(m, (0, 0, 1), -900, 400), konst(m, 0.0, -900, 260), 0.0
    code = r'''
float a = saturate((L - (1 - Anteil)) * 4.0) * 0.7;
float3 c = B.rgb * Ton * lerp(0.88, 1.08, Mak);
return lerp(c, LB.rgb, a);
'''
    c = custom(m, code, ['B', 'Ton', 'Mak', 'LB', 'L', 'Anteil'], -700, 0, unreal.CustomMaterialOutputType.CMOT_FLOAT3)
    verbinden(b, c, 'B')
    verbinden(konst(m, ton, -900, 100), c, 'Ton')
    verbinden(mak, c, 'Mak')
    verbinden(lb, c, 'LB')
    verbinden(lmk, c, 'L')
    verbinden(konst(m, anteil, -900, 320), c, 'Anteil')
    mel.connect_material_property(c, '', unreal.MaterialProperty.MP_BASE_COLOR)
    nc = custom(m, 'float a = saturate((L - (1 - Anteil)) * 4.0) * 0.7; return normalize(lerp(N.rgb, LN.rgb, a));',
                ['N', 'LN', 'L', 'Anteil'], -700, 300, unreal.CustomMaterialOutputType.CMOT_FLOAT3)
    verbinden(n, nc, 'N')
    verbinden(ln, nc, 'LN')
    verbinden(lmk, nc, 'L')
    verbinden(konst(m, anteil, -900, 520), nc, 'Anteil')
    mel.connect_material_property(nc, '', unreal.MaterialProperty.MP_NORMAL)
    r = custom(m, 'return saturate(O.g * RM);', ['O', 'RM'], -700, 600, unreal.CustomMaterialOutputType.CMOT_FLOAT1)
    verbinden(o, r, 'O')
    verbinden(konst(m, rauh_mul, -900, 650), r, 'RM')
    mel.connect_material_property(r, '', unreal.MaterialProperty.MP_ROUGHNESS)
    mel.connect_material_property(o, 'R', unreal.MaterialProperty.MP_AMBIENT_OCCLUSION)
    if s.get('H'):
        tiefe(m, t, s['H'], hub_cm)  # Fugen und Steinkanten als echte Vertiefung
    else:  # Satz ohne Hoehenkarte (Betonplatten): Umgebungsverdeckung als Naeherung, Fugen sind dort dunkel
        tiefe(m, t, s['ORM'], hub_cm * 0.6, kanal='R', masken=True)
    mel.recompile_material(m)
    unreal.EditorAssetLibrary.save_loaded_asset(m, False)
    return m


DETAIL = {}


def materialien():
    asph, _ = P4['asphalt_satz']()
    DETAIL['asphalt'] = asph
    DETAIL['laub'] = fab_satz('vetladiaw')
    gehweg = fab_belag('M_SR_Gehweg', 'vl0fceco', 2.0, ton=(0.42, 0.41, 0.39), laub=0.0)  # gealtert, dunkler (Foto 081156)
    rinne = fab_belag('M_SR_Rinne', 'thsnbf3k', 1.0, ton=(0.55, 0.54, 0.52), laub=0.0, hub_cm=2.5)
    park = fab_belag('M_SR_Parkstreifen', 'vl0fceco', 2.0, ton=(0.36, 0.35, 0.34), dreh=90, laub=0.0)
    mats = {
        'M_SR_Asphalt': asphalt_mat(),
        'M_SR_AsphaltRand': asphaltrand_mat(),
        # Gehweg: Megascans-Betonplatten (Fotos: graue Platten ~30 x 20), Laub am Rand
        'M_SR_Gehweg': gehweg or belag('M_SR_Gehweg', (0.30, 0.20), 0.004, 0.5, (0.42, 0.41, 0.39), 0.07,
                                       (0.16, 0.15, 0.13), 0.78, korn=0.45, detail_m=0.5),
        # Parkstreifen: dunkleres Betonpflaster 20 x 10 quer verlegt (Reihen laengs)
        'M_SR_Parkstreifen': park or belag('M_SR_Parkstreifen', (0.10, 0.20), 0.005, 0.5, (0.33, 0.32, 0.31), 0.10,
                                   (0.12, 0.11, 0.10), 0.82, korn=0.5, detail_m=0.5),
        # Rinne: 3 Reihen Granit-Kleinpflaster ~10 cm, unregelmaessig
        'M_SR_Rinne': rinne or belag('M_SR_Rinne', (0.105, 0.10), 0.010, 0.37, (0.38, 0.37, 0.36), 0.16, (0.10, 0.09, 0.08), 0.72,
                            fase=0.012, korn=0.8, jitter=0.6, detail_m=0.3),
        # Granitborde: 1-m-Steine, 4 mm Fuge
        'M_SR_Granit': belag('M_SR_Granit', (1.0, 5.0), 0.004, 0.0, (0.30, 0.295, 0.29), 0.10, (0.10, 0.09, 0.08), 0.72,
                             fase=0.004, korn=0.9, detail_m=0.35, hub_cm=0.6),  # verwittert, nicht neu
        # Tiefborde Beton 1 m
        'M_SR_Beton': belag('M_SR_Beton', (1.0, 5.0), 0.004, 0.0, (0.33, 0.32, 0.30), 0.08, (0.12, 0.11, 0.10), 0.88,
                            fase=0.004, korn=0.6, detail_m=0.5, hub_cm=0.5),
        'M_SR_Gruen': boden_mat('M_SR_Gruen', 0.75, (0.85, 0.88, 0.80)),
        'M_SR_Beet': boden_mat('M_SR_Beet', 0.15, (0.75, 0.72, 0.68)),
        'M_SR_Hecke': einfach('M_SR_Hecke', (0.035, 0.055, 0.015), 0.95),
        'M_SR_Mast': einfach('M_SR_Mast', (0.30, 0.31, 0.32), 0.45, metall=0.7, zweiseitig=True),
        'M_SR_Leuchtglas': einfach('M_SR_Leuchtglas', (0.85, 0.85, 0.82), 0.2, zweiseitig=True),
        'M_SR_Schacht': schacht_mat(),
        'M_SR_Sockel': einfach('M_SR_Sockel', (0.20, 0.19, 0.18), 0.9),
        'M_SR_Tuer': einfach('M_SR_Tuer', (0.10, 0.075, 0.06), 0.5),
        'M_SR_Rahmen': einfach('M_SR_Rahmen', (0.80, 0.80, 0.78), 0.45),
        'M_SR_Glas': einfach('M_SR_Glas', (0.02, 0.025, 0.03), 0.04, metall=0.6),
    }
    return mats


def zuweisen(sm, mats):
    for i, s in enumerate(sm.get_editor_property('static_materials')):
        n = str(s.get_editor_property('material_slot_name')).split('.')[0]
        if n in mats:
            sm.set_material(i, mats[n])
        else:
            log('kein Material fuer Slot', sm.get_name(), n)


# ----------------------------------------------------------------------------- Karte
def lokal_d(x, y):
    """Querabstand zur Achse (Ost positiv) und Achsindex"""
    best = None
    for k, (ax, ay, nx, ny, zc) in enumerate(SR['achse']):
        dd = (x - ax) ** 2 + (y - ay) ** 2
        if best is None or dd < best[0]:
            best = (dd, k)
    ax, ay, nx, ny, zc = SR['achse'][best[1]]
    return (x - ax) * nx + (y - ay) * ny, best[1], math.sqrt(best[0])


def ism_actor(eas, label, mesh, instanzen, ordner, schatten=True, cull=None, transforms=None, wind=True):
    a = eas.spawn_actor_from_class(unreal.Actor, unreal.Vector(0, 0, 0))
    a.set_actor_label(label)
    a.set_folder_path(ordner)
    sds = unreal.get_engine_subsystem(unreal.SubobjectDataSubsystem)
    h = sds.k2_gather_subobject_data_for_instance(a)
    wurzel = None
    if not h or not unreal.SubobjectDataBlueprintFunctionLibrary.get_object(unreal.SubobjectDataBlueprintFunctionLibrary.get_data(h[0])):
        pass
    p = unreal.AddNewSubobjectParams(parent_handle=h[0], new_class=unreal.HierarchicalInstancedStaticMeshComponent,
                                     blueprint_context=None)
    nh, grund = sds.add_new_subobject(p)
    c = unreal.SubobjectDataBlueprintFunctionLibrary.get_object(unreal.SubobjectDataBlueprintFunctionLibrary.get_data(nh))
    c.set_static_mesh(mesh)
    c.set_editor_property('cast_shadow', schatten)
    # Leistung: Wind nur in der Naehe (Bewegungsdaten), Schattencache nicht durch Wind ungueltig machen
    if wind:
        sanft(c, 2500)
    if cull:
        c.set_editor_property('instance_end_cull_distance', cull)
    c.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
    ts = transforms or [unreal.Transform(U(x, y, z), unreal.Rotator(0, 0, -yaw), unreal.Vector(s, s, s)) for x, y, z, yaw, s in instanzen]
    c.add_instances(ts, False, True)
    return a


def hainbuche_mi():
    """Heckenlaub: Buchs-Laubmodell mit hellerem, gelbgruenem Hainbuchen-Ton (ein freies Hainbuchen-Modell
    liess sich aus Fab nicht laden; Fotos 081111/081156 zeigen eine Hainbuchen-/Buchenhecke)"""
    eltern = unreal.load_asset('/Game/Fab/Megascans/Plants/Boxwood_wfypfa3ha/High/wfypfa3ha_tier_1/Materials/MI_wfypfa3ha')
    pfad = f'{MAT}/MI_SR_Hainbuche'
    mi = unreal.load_asset(pfad) if eal.does_asset_exist(pfad) else \
        at.create_asset('MI_SR_Hainbuche', MAT, unreal.MaterialInstanceConstant, unreal.MaterialInstanceConstantFactoryNew())
    mel.set_material_instance_parent(mi, eltern)
    mel.set_material_instance_static_switch_parameter_value(mi, 'Tint Base Color', True)
    mel.set_material_instance_vector_parameter_value(mi, 'Base Color Tint', unreal.LinearColor(0.62, 0.70, 0.40, 1))  # dunkel und dicht wie auf den Fotos (Bildpruefung 12.12.)
    mel.set_material_instance_static_switch_parameter_value(mi, 'use Color Variations', True)
    mel.set_material_instance_vector_parameter_value(mi, 'Color Var Color 01', unreal.LinearColor(0.09, 0.15, 0.04, 1))
    mel.set_material_instance_vector_parameter_value(mi, 'Color Var Color 02', unreal.LinearColor(0.12, 0.13, 0.05, 1))
    mel.set_material_instance_scalar_parameter_value(mi, 'Local Random Color Variation', 0.35)
    mel.update_material_instance(mi)
    unreal.EditorAssetLibrary.save_loaded_asset(mi, False)
    return mi


def mesh_aus_foliage(ft_pfad):
    ft = unreal.load_asset(ft_pfad)
    try:
        return ft.get_editor_property('mesh')
    except Exception:
        return None


def sanft(komp, wpo_cm):
    """Windbewegung (World Position Offset) nur bis wpo_cm Entfernung; Schatten werden wie starre
    Objekte zwischengespeichert, Wind macht den Schattencache nicht mehr jedes Bild ungueltig"""
    for k, v in (('world_position_offset_disable_distance', wpo_cm),
                 ('shadow_cache_invalidation_behavior', unreal.ShadowCacheInvalidationBehavior.RIGID)):
        try:
            komp.set_editor_property(k, v)
        except Exception as e:
            log('nicht gesetzt', k, e)


HECKE_OBEN = 1.05  # m ueber Gehweg; Fotos: Hecke niedriger als der Verteilerkasten (1,45 m)


def hecke_kappen(buchs):
    """Blattinstanzen so absenken, dass ihre Oberkante (Pivot + Meshhoehe * Skala) hoechstens HECKE_OBEN
    ueber der naechsten Achshoehe liegt. Vorher ragten sie bis ~1,6 m (Messung 12.12.)."""
    bb = buchs.get_bounding_box()
    mh = (bb.max.z - max(bb.min.z, 0.0)) / 100.0
    A = SR['achse']
    aus, n = [], 0
    for x, y, z, w, s in SR['hecke']:
        zc = min(A, key=lambda a: (a[0] - x) ** 2 + (a[1] - y) ** 2)[4] + 0.12
        ueber = z + mh * s - (zc + HECKE_OBEN)
        if ueber > 0:
            z -= ueber
            n += 1
        aus.append([x, y, z, w, s])
    log('Hecke gekappt', n, 'von', len(aus), 'Meshhoehe', round(mh, 2))
    return aus


def nanite_nutzung(eas, ordner):
    """Usage-Flag 'Nanite' an den Grundmaterialien setzen, sonst nimmt Nanite das Default Material
    (Warnung 'missing usage flag Nanite' im Messlauf f3)"""
    basen = {}
    for a in eas.get_all_level_actors():
        if str(a.get_folder_path()) not in ordner:
            continue
        for c in a.get_components_by_class(unreal.StaticMeshComponent):
            for k in range(c.get_num_materials()):
                m = c.get_material(k)
                while isinstance(m, unreal.MaterialInstance):
                    m = m.get_editor_property('parent')
                if m:
                    basen[m.get_path_name()] = m
    for m in basen.values():
        if not m.get_editor_property('used_with_nanite'):
            m.set_editor_property('used_with_nanite', True)
            unreal.MaterialEditingLibrary.recompile_material(m)
            eal.save_loaded_asset(m, False)
    log('Nanite-Usage gesetzt', sorted(basen))


def nanite_kopie(sm):
    """Kopie eines Meshes mit Nanite (Laub: Preserve Area), unter /Game/Hameln/Meshes"""
    pfad = '/Game/Hameln/Meshes/' + sm.get_name() + '_Nanite'
    if not eal.does_asset_exist(pfad):
        eal.duplicate_asset(sm.get_path_name().split('.')[0], pfad)
    k = unreal.load_asset(pfad)
    ns = k.get_editor_property('nanite_settings')
    ns.set_editor_property('enabled', True)
    try:  # 5.8: Enum 'Shape Preservation' statt Haken 'Preserve Area'
        ns.set_editor_property('shape_preservation', unreal.NaniteShapePreservation.PRESERVE_AREA)
    except Exception as e:
        log('Shape Preservation nicht gesetzt', e, [p for p in dir(ns) if 'pres' in p.lower()])
    k.set_editor_property('nanite_settings', ns)
    eal.save_loaded_asset(k, False)
    return k


def nanite_wuerfel():
    """Engine-Wuerfel ist kein Nanite-Netz; Fenster/Tueren/Sockel (tausende Instanzen mit Schatten) brauchen Nanite,
    sonst sind sie in Virtual Shadow Maps teuer (Soll-Pruefliste, Netz: Nanite an)"""
    pfad = '/Game/Hameln/Meshes/SM_Wuerfel_Nanite'
    if not eal.does_asset_exist(pfad):
        eal.duplicate_asset('/Engine/BasicShapes/Cube', pfad)
    sm = unreal.load_asset(pfad)
    ns = sm.get_editor_property('nanite_settings')
    if not ns.get_editor_property('enabled'):
        ns.set_editor_property('enabled', True)
        sm.set_editor_property('nanite_settings', ns)
        eal.save_loaded_asset(sm, False)
    return sm


def fassaden_details(eas, mats):
    """Fenster, Haustueren und Sockel auf die LoD2-Baukoerper entlang des Abschnitts.
    Fenster aus einfachen Bauteilen (Rahmen, Kreuz, Glas, Fensterbank); ihre Lage ist schematisch
    (Geschossraster 2,8 m, Achsabstand ~3 m), nicht vermessen."""
    import json as _j
    H0 = _j.load(open(os.path.join(AUF, 'ursprung.json')))['H0']
    geb = _j.load(open(os.path.join(AUF, 'gebaeude_lod2.json'), encoding='utf-8'))
    A = SR['achse']
    wuerfel = nanite_wuerfel()

    def nah(x, y):
        return min((x - a[0]) ** 2 + (y - a[1]) ** 2 for a in A) < 75 ** 2

    alle = {z: {'glas': [], 'rahmen': [], 'bank': [], 'tuer': [], 'sockel': []} for z in (False, True)}
    teile = alle[False]

    def quader(art, p0, tx, ty, nx, ny, t, z, b, h, tiefe, vor):
        x = p0[0] + tx * t + nx * vor
        y = p0[1] + ty * t + ny * vor
        aktuell[0][art].append(unreal.Transform(U(x, y, z), unreal.Rotator(0, 0, math.degrees(math.atan2(-ty, tx))),
                                           unreal.Vector(b, tiefe, h)))

    nfen = 0
    aktuell = [teile]
    for g in geb:
        if g['zone'] != 'B':
            continue
        boden = [f for f in g['flaechen'] if f['art'] == 'boden']
        if not boden:
            continue
        br = boden[0]['ringe'][0]
        cx, cy = sum(p[0] for p in br) / len(br), sum(p[1] for p in br) / len(br)
        if not nah(cx, cy):
            continue
        aktuell[0] = alle[bool(g['ziel'])]  # Bestandsbau: eigene Ebene, mit ausblendbar
        waende = []
        for f in g['flaechen']:
            if f['art'] != 'wand':
                continue
            r = f['ringe'][0]
            zs = sorted(set(round(p[2], 2) for p in r))
            basis = zs[0]
            oben = [z for z in zs if z > basis + 1.0]
            if not oben:
                continue
            unten = [p for p in r if abs(p[2] - basis) < 0.05]
            if len(unten) < 2:
                continue
            p0 = unten[0]
            p1 = max(unten, key=lambda p: (p[0] - p0[0]) ** 2 + (p[1] - p0[1]) ** 2)
            L = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
            if L < 1.5:
                continue
            tx, ty = (p1[0] - p0[0]) / L, (p1[1] - p0[1]) / L
            nx, ny = ty, -tx
            mx, my = (p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2
            if (mx - cx) * nx + (my - cy) * ny < 0:
                nx, ny = -nx, -ny
            waende.append((p0, tx, ty, nx, ny, L, basis - H0, min(oben) - H0, mx, my))
        if not waende:
            continue

        def zur_strasse(w):
            a = min(A, key=lambda a: (a[0] - w[8]) ** 2 + (a[1] - w[9]) ** 2)
            dx, dy = a[0] - w[8], a[1] - w[9]
            return (dx * w[3] + dy * w[4]) / (math.hypot(dx, dy) or 1)
        tuerwand = max(waende, key=lambda w: (w[5] > 4) * 10 + zur_strasse(w))
        for w in waende:
            p0, tx, ty, nx, ny, L, zb, zt, mx, my = w
            q = lambda art, t, z, b, h, tf, vor: quader(art, p0, tx, ty, nx, ny, t, z, b, h, tf, vor)
            q('sockel', L / 2, zb + 0.20, L + 0.06, 0.55, 0.06, 0.03)          # Sockel 45 cm, dunkler Putz
            if L < 3.0:
                continue
            geschosse = max(1, int((zt - zb - 0.4) / 2.8))
            n = max(1, int((L - 1.0) / 3.0))
            for k in range(n):
                t = (k + 0.5) * L / n
                for e in range(geschosse):
                    if w is tuerwand and e == 0 and k == n // 2:
                        q('tuer', t, zb + 0.35 + 1.1, 1.1, 2.2, 0.06, 0.01)
                        q('rahmen', t, zb + 0.35 + 2.24, 1.26, 0.08, 0.08, 0.04)
                        q('rahmen', t - 0.6, zb + 0.35 + 1.1, 0.08, 2.28, 0.08, 0.04)
                        q('rahmen', t + 0.6, zb + 0.35 + 1.1, 0.08, 2.28, 0.08, 0.04)
                        q('bank', t, zb + 0.30, 1.6, 0.12, 0.9, 0.45)          # Eingangsstufe
                        continue
                    zu = zb + 0.6 + e * 2.8 + 0.9          # Unterkante Fenster (Bruestung 90 cm)
                    bw, hw = 1.25, 1.40
                    zm = zu + hw / 2
                    q('glas', t, zm, bw - 0.1, hw - 0.1, 0.01, 0.012)
                    for dz in (-hw / 2 + 0.035, hw / 2 - 0.035):
                        q('rahmen', t, zm + dz, bw, 0.07, 0.07, 0.035)
                    for dt in (-bw / 2 + 0.035, 0.0, bw / 2 - 0.035):
                        q('rahmen', t + dt, zm, 0.07 if dt else 0.06, hw, 0.07, 0.035)
                    q('bank', t, zu - 0.02, bw + 0.12, 0.04, 0.16, 0.08)       # Fensterbank
                    nfen += 1
    farben = {'glas': 'M_SR_Glas', 'rahmen': 'M_SR_Rahmen', 'bank': 'M_SR_Beton', 'tuer': 'M_SR_Tuer', 'sockel': 'M_SR_Sockel'}
    for ziel, satz in alle.items():
        for art, ts in satz.items():
            if not ts:
                continue
            a = ism_actor(eas, ('Bestand_' if ziel else 'Fassade_') + art.capitalize(), wuerfel, None,
                          'Bestand' if ziel else 'Quartier/Fassaden',
                          schatten=art in ('rahmen', 'bank', 'sockel'), cull=30000, transforms=ts, wind=False)
            for c in a.get_components_by_class(unreal.HierarchicalInstancedStaticMeshComponent):
                c.set_material(0, mats[farben[art]])
    log('Fassaden: Fenster', nfen, 'Tueren', len(alle[False]['tuer']) + len(alle[True]['tuer']))


def unsichtbar_mat():
    m = material('M_SR_Unsichtbar')
    m.set_editor_property('blend_mode', unreal.BlendMode.BLEND_MASKED)
    mel.connect_material_property(konst(m, 0.0, -400, 0), '', unreal.MaterialProperty.MP_OPACITY_MASK)
    mel.recompile_material(m)
    unreal.EditorAssetLibrary.save_loaded_asset(m, False)
    return m


def autos_setzen(eas):
    """Geparkte Autos in den Buchten der Ostseite (Fotos 081111, 093432); Fab 'Compact Hatchback' (CC BY, RCC Design).
    Das Modell bringt eine Bodenplatte mit, deren Materialslot wird unsichtbar geschaltet."""
    auto = unreal.load_asset('/Game/Fab/Compact_Hatchback/Unity2Skfb/StaticMeshes/Unity2Skfb')
    if not auto or not SR.get('autos'):
        log('Autos: Modell oder Positionen fehlen')
        return
    weg = unsichtbar_mat()
    if 'kollision' in ZUSATZ:
        komplex_kollision(auto)
    for i, (x, y, z, w) in enumerate(SR['autos']):
        a = eas.spawn_actor_from_class(unreal.StaticMeshActor, U(x, y, z), unreal.Rotator(0, 0, -w))
        c = a.static_mesh_component
        c.set_static_mesh(auto)
        for k, s in enumerate(auto.get_editor_property('static_materials')):
            if 'concrete' in str(s.get_editor_property('material_slot_name')).lower():
                c.set_material(k, weg)
        a.set_actor_label(f'Auto_{i:02d}')
        a.set_folder_path('Strassenraum/Autos')
    log('Autos', len(SR['autos']))


def komplex_kollision(sm):
    """Kollision aus dem Sichtnetz (Fab-Modelle ohne eigene Kollisionskoerper)"""
    bs = sm.get_editor_property('body_setup')
    if bs:
        bs.set_editor_property('collision_trace_flag', unreal.CollisionTraceFlag.CTF_USE_COMPLEX_AS_SIMPLE)
        unreal.EditorAssetLibrary.save_loaded_asset(sm, False)


def sperre(eas, x, y, z, d, h, label, ordner):
    """Unsichtbarer Zylinder als Kollision (Baumstamm), im Spiel verborgen"""
    a = eas.spawn_actor_from_class(unreal.StaticMeshActor, U(x, y, z + h / 2), unreal.Rotator(0, 0, 0))
    c = a.static_mesh_component
    c.set_static_mesh(unreal.load_asset('/Engine/BasicShapes/Cylinder'))
    a.set_actor_scale3d(unreal.Vector(d, d, h))
    c.set_editor_property('cast_shadow', False)
    c.set_editor_property('visible_in_ray_tracing', False)
    c.set_editor_property('visible', False)
    c.set_collision_profile_name('BlockAll')
    a.set_actor_hidden_in_game(True)
    a.set_actor_label(label)
    a.set_folder_path(ordner)
    return a


def randnebel(eas):
    """Local Fog Volumes hinter den Abschnittsenden: das Modell laeuft im Dunst aus statt hart abzubrechen"""
    A = SR['achse']
    for k, (i0, i1) in enumerate(((0, 6), (-1, -7))):
        x0, y0 = A[i0][0], A[i0][1]
        dx, dy = x0 - A[i1][0], y0 - A[i1][1]
        l = math.hypot(dx, dy) or 1
        x, y = x0 + dx / l * 45, y0 + dy / l * 45
        try:
            a = eas.spawn_actor_from_class(unreal.LocalFogVolume, U(x, y, A[i0][4] + 5), unreal.Rotator(0, 0, 0))
            a.set_actor_scale3d(unreal.Vector(40, 40, 12))  # Einheitskugel mit 1 m Radius -> 80 m breit, 24 m hoch
            c = a.get_component_by_class(unreal.LocalFogVolumeComponent)
            for p, v in (('radial_fog_extinction', 0.6), ('height_fog_extinction', 0.4), ('height_fog_falloff', 400.0),
                         ('fog_albedo', unreal.LinearColor(0.85, 0.88, 0.92, 1)), ('fog_phase_g', 0.2)):
                try:
                    c.set_editor_property(p, v)
                except Exception as e:
                    log('Randnebel Eigenschaft', p, e)
            a.set_actor_label(f'Randnebel_{k}')
            a.set_folder_path('Strassenraum/Nebel')
        except Exception as e:
            log('Randnebel nicht gesetzt', e)
    log('Randnebel gesetzt')


def decal_mat(name, kennung):
    """Deferred-Decal-Material aus einem Megascans-Decal (gltf-Import: Texturen B[-O], N, ORM)"""
    reg = unreal.AssetRegistryHelpers.get_asset_registry()
    s = {}
    for a in reg.get_assets_by_path('/Game/Fab', recursive=True):
        n = str(a.asset_name)
        if kennung.lower() in n.lower() and str(a.asset_class_path.asset_name) == 'Texture2D':
            for k in ('B-O', 'B', 'N', 'ORM', 'O'):
                if n.upper().endswith('_' + k) and k not in s:
                    s[k] = unreal.load_asset(str(a.package_name))
    farbe = s.get('B-O') or s.get('B')
    if not farbe:
        log('Decal-Texturen fehlen', kennung, list(s))
        return None
    m = material(name)
    m.set_editor_property('material_domain', unreal.MaterialDomain.MD_DEFERRED_DECAL)
    m.set_editor_property('blend_mode', unreal.BlendMode.BLEND_TRANSLUCENT)
    b = ausdruck(m, unreal.MaterialExpressionTextureSample, -700, 0, texture=farbe)
    mel.connect_material_property(b, 'RGB', unreal.MaterialProperty.MP_BASE_COLOR)
    if 'B-O' in s:
        mel.connect_material_property(b, 'A', unreal.MaterialProperty.MP_OPACITY)
    elif 'O' in s:
        o = ausdruck(m, unreal.MaterialExpressionTextureSample, -700, 600, texture=s['O'],
                     sampler_type=unreal.MaterialSamplerType.SAMPLERTYPE_LINEAR_GRAYSCALE)
        mel.connect_material_property(o, 'R', unreal.MaterialProperty.MP_OPACITY)
    if 'N' in s:
        n = ausdruck(m, unreal.MaterialExpressionTextureSample, -700, 250, texture=s['N'],
                     sampler_type=unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL)
        mel.connect_material_property(n, 'RGB', unreal.MaterialProperty.MP_NORMAL)
    if 'ORM' in s:
        r = ausdruck(m, unreal.MaterialExpressionTextureSample, -700, 450, texture=s['ORM'],
                     sampler_type=unreal.MaterialSamplerType.SAMPLERTYPE_MASKS)
        mel.connect_material_property(r, 'G', unreal.MaterialProperty.MP_ROUGHNESS)
    mel.recompile_material(m)
    unreal.EditorAssetLibrary.save_loaded_asset(m, False)
    return m


def decals_setzen(eas):
    """Gebrauchsspuren als Decals: Laub in Rinne und an Baumscheiben, Risse im Asphalt,
    Oelflecken in den Parkbuchten, Moos am Heckenfuss und an der Gehweghinterkante"""
    import random
    rnd = random.Random(7)
    A = SR['achse']
    laub = unreal.load_asset('/Game/Fab/Megascans/Decals/Fallen_Leaves_sksrbch/High/sksrbch_tier_1/Materials/MI_sksrbch')
    def mi(pfad, name, kennung):  # Megascans-Decal-Instanz, sonst eigenes Decal-Material aus den Texturen
        return unreal.load_asset(pfad) if eal.does_asset_exist(pfad) else decal_mat(name, kennung)
    arten = {'laub': laub,
             'riss': mi('/Game/Fab/Megascans/Decals/Asphalt_Crack_rmopu2p2/Medium/rmopu2p2_tier_2/Materials/MI_rmopu2p2', 'M_SR_Decal_Riss', 'rmopu2p2'),
             'oel': mi('/Game/Fab/Megascans/Decals/Oil_Stain_sdfplbi/Medium/sdfplbi_tier_2/Materials/MI_sdfplbi', 'M_SR_Decal_Oel', 'sdfplbi'),
             'moos': mi('/Game/Fab/Megascans/Decals/Moss_Patch_tjxpndh/Medium/tjxpndh_tier_2/Materials/MI_tjxpndh', 'M_SR_Decal_Moos', 'tjxpndh')}

    def setze(art, i, d, groesse, dz=0.05):
        m = arten.get(art)
        if not m:
            return 0
        x, y, nx, ny, zc = A[max(0, min(len(A) - 1, i))]
        a = eas.spawn_actor_from_class(unreal.DecalActor, U(x + d * nx, y + d * ny, zc + dz),
                                       unreal.Rotator(rnd.uniform(0, 360), -90, 0))
        a.set_decal_material(m)
        dc = a.get_component_by_class(unreal.DecalComponent)
        dc.set_editor_property('decal_size', unreal.Vector(40, groesse * 50, groesse * 50 * rnd.uniform(0.7, 1.0)))
        a.set_actor_label(f'Decal_{art}_{i:03d}')
        a.set_folder_path('Strassenraum/Decals')
        return 1
    n = 0
    for i in range(0, len(A), 3):                      # Laub in beiden Rinnen, unregelmaessig
        for d in (-3.0, 3.0):
            if rnd.random() < 0.55:
                n += setze('laub', i + rnd.randint(-1, 1), d + rnd.uniform(-0.15, 0.15), rnd.uniform(0.7, 1.4))
    for i in range(4, len(A), 11):                     # Risse im Asphalt
        if rnd.random() < 0.7:
            n += setze('riss', i, rnd.uniform(-2.3, 2.3), rnd.uniform(1.0, 2.0), 0.08)
    for x, y, z, w in SR['autos']:                     # Oelflecken unter und neben den Autos
        i = min(range(len(A)), key=lambda k: (A[k][0] - x) ** 2 + (A[k][1] - y) ** 2)
        for ds in (0, 9):
            n += setze('oel', i + ds, 4.2 + rnd.uniform(-0.3, 0.3), rnd.uniform(0.6, 1.1), 0.10)
    for i in range(0, len(A), 4):                      # Moos an Gehweghinterkante und Heckenfuss
        if rnd.random() < 0.5:
            n += setze('moos', i, rnd.choice((-6.95, 6.95)), rnd.uniform(0.4, 0.8), 0.15)
    log('Decals', n, {k: bool(v) for k, v in arten.items()})


def karte(netz, mats):
    les = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
    les.load_level(KARTE)
    eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    korr = SR['korridor']
    # alte Eintraege dieses Schritts entfernen (wiederholbar)
    weg, behalten = 0, []
    for a in eas.get_all_level_actors():
        f = str(a.get_folder_path())
        if f.startswith('Strassenraum') or f.startswith('Quartier/Fassaden') or \
                a.get_actor_label() in ('Bestand_Glas', 'Bestand_Rahmen', 'Bestand_Bank', 'Bestand_Tuer', 'Bestand_Sockel'):
            eas.destroy_actor(a)
            continue
        if a.get_actor_label().startswith('Baum_'):
            l = a.get_actor_location()
            x, y = l.x / 100, -l.y / 100
            d, k, abst = lokal_d(x, y)
            laengs = math.sqrt(max(abst ** 2 - d ** 2, 0))
            if laengs < 1.5 and abs(d) < 9.3:
                if False:
                    behalten.append((x, y))
                else:
                    eas.destroy_actor(a)
                    weg += 1
    log(f'Baeume im Strassenraum entfernt: {weg}, im Gruenstreifen behalten: {len(behalten)}')

    def setzen(mesh, lage, yaw, label, ordner='Strassenraum'):
        a = eas.spawn_actor_from_class(unreal.StaticMeshActor, lage, unreal.Rotator(0, 0, yaw))
        a.static_mesh_component.set_static_mesh(mesh)
        a.set_actor_label(label)
        a.set_folder_path(ordner)
        return a

    setzen(netz['strassenraum_reherweg'], unreal.Vector(0, 0, 0), 0, 'Strassenraum_Reherweg')
    for i, (x, y, z, w) in enumerate(SR['leuchten']):
        setzen(netz['leuchte'], U(x, y, z), -w, f'Leuchte_{i:02d}', 'Strassenraum/Ausstattung')
    # Schachtdeckel: Megascans-Gussdeckel, auf 62 cm skaliert, Oberkante 3 mm ueber Asphalt
    fab_schacht = unreal.load_asset('/Game/Fab/Megascans/3D/Metal_Manhole_Cover_wdlmdgebw/High/wdlmdgebw_tier_1/StaticMeshes/wdlmdgebw_tier_1')
    for i, (x, y, z, w) in enumerate(SR['schaechte']):
        if fab_schacht:
            bb = fab_schacht.get_bounding_box()
            dm = max(bb.max.x - bb.min.x, bb.max.y - bb.min.y)
            sk = 62.0 / dm
            lage = U(x, y, z)
            lage.z += 0.3 - bb.max.z * sk
            a = setzen(fab_schacht, lage, -w, f'Schacht_{i:02d}', 'Strassenraum/Ausstattung')
            a.set_actor_scale3d(unreal.Vector(sk, sk, sk))
        else:
            a = setzen(netz['schacht'], U(x, y, z), -w, f'Schacht_{i:02d}', 'Strassenraum/Ausstattung')
        a.static_mesh_component.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
    # Verteilerkasten an der Hecke vor dem Grundstueck (Foto 081156), Megascans
    kasten = next((unreal.load_asset(str(a.package_name)) for a in
                   unreal.AssetRegistryHelpers.get_asset_registry().get_assets_by_path('/Game/Fab/Megascans/3D', recursive=True)
                   if 'ujzfde2' in str(a.asset_name) and str(a.asset_class_path.asset_name) == 'StaticMesh'), None)
    if kasten:
        kx, ky, kz, kw = SR['kasten']
        if 'kollision' in ZUSATZ:
            komplex_kollision(kasten)
        ka = setzen(kasten, U(kx, ky, kz), -(kw + 180), 'Verteilerkasten', 'Strassenraum/Ausstattung')
        ka.set_actor_scale3d(unreal.Vector(1, 1, 1.05))  # Oberkante knapp ueber der Hecke wie auf dem Foto
    log('Schacht Fab:', bool(fab_schacht), 'Kasten:', bool(kasten))

    # Strassenbaeume: wo kein Bestandsbaum steht; Megaplants statisch (Buche/Eiche), 11-14 m
    # wie auf den Fotos: freistehend, breite Krone -> Megascans Spitzahorn 'Field' (Fab, frei)
    varianten = []
    for pf in ('/Game/NorwayMaple/Geometry/SimpleWind/SM_NorwayMaple_Field_01',
               '/Game/NorwayMaple/Geometry/SimpleWind/SM_NorwayMaple_Field_02'):
        sm = unreal.load_asset(pf)
        if sm:
            bb = sm.get_bounding_box()
            varianten.append((sm, bb.max.z - bb.min.z, pf, False))
    if not varianten:
        varianten = [v for v in P4['baumarten']() if 'Birch' not in v[2] and v[1] >= 1300]
    log('Baumvarianten Strasse:', [(v[2].split('/')[-1], round(v[1] / 100, 1)) for v in varianten])
    import random
    rnd = random.Random(7)
    n = 0
    for x, y, z, w in SR['baeume']:
        if any(math.hypot(x - bx, y - by) < 5.0 for bx, by in behalten):
            continue
        netz_b, mh, art, skelett = rnd.choice(varianten)
        h = rnd.uniform(1250, 1450)  # x1,3 in der Hoehe -> 16-19 m
        sk = h / mh
        if skelett:
            a = eas.spawn_actor_from_class(unreal.SkeletalMeshActor, U(x, y, z - 0.1), unreal.Rotator(0, 0, w))
            a.skeletal_mesh_component.set_skeletal_mesh_asset(netz_b)
        else:
            a = eas.spawn_actor_from_class(unreal.StaticMeshActor, U(x, y, z - 0.1), unreal.Rotator(0, 0, w))
            a.static_mesh_component.set_static_mesh(netz_b)
        a.set_actor_scale3d(unreal.Vector(sk, sk, sk * 1.3))  # Kronenansatz hoeher (Fotos: Aeste deutlich ueber Kopfhoehe)
        if not skelett:
            sanft(a.static_mesh_component, 4000)
        a.set_actor_label(f'Strassenbaum_{n:02d}')
        if 'kollision' in ZUSATZ:
            sperre(eas, x, y, z - 0.1, 0.45, 3.0, f'Stamm_Kollision_{n:02d}', 'Strassenraum/Baeume')
        a.set_folder_path('Strassenraum/Baeume')
        n += 1
    log('Strassenbaeume neu:', n)

    # Grashalme (Megascans Grasbueschel) und Heckenblaetter (Buchs)
    halme = [unreal.load_asset(p) for p in ('/Game/Scheessel_Garten/Rasen/SM_rbojr_VarA_Halme',
                                            '/Game/Scheessel_Garten/Rasen/SM_rbojr_VarB_Halme',
                                            '/Game/Scheessel_Garten/Rasen/SM_rbptq_VarA_Halme')]
    halme = [h for h in halme if h]
    gras = [[x, y, z, w, s * 0.45] for x, y, z, w, s in SR['gras']]  # gemaehter Rasen (Fotos), ca. 8-12 cm
    for k, hm in enumerate(halme):
        ism_actor(eas, f'Gras_{k}', hm, gras[k::len(halme)], 'Strassenraum/Gras', schatten=False, cull=6000)
    buchs = mesh_aus_foliage('/Game/Scheessel_Garten/Vegetation/FT_wfypfa3ha_VarA')
    if buchs:
        hl = ism_actor(eas, 'Hecke_Blaetter', buchs, hecke_kappen(buchs),
                       'Strassenraum/Hecke', schatten=True)
        hmi = hainbuche_mi()
        for c in hl.get_components_by_class(unreal.HierarchicalInstancedStaticMeshComponent):
            for k in range(c.get_num_materials()):
                c.set_material(k, hmi)
    log('Halme', len(gras), 'Heckenblaetter', len(SR['hecke']), 'Buchs', buchs)
    # Messvariante: dieselben Instanzen mit Nanite-Kopien der Meshes, im Spiel zunaechst verborgen.
    # Das Messwerkzeug schaltet 'gras' aus und 'gras_nanite' ein (Soll-Liste: Nanite an, Epic: Nanite Foliage).
    for k, hm in enumerate(halme):
        a = ism_actor(eas, f'GrasNanite_{k}', nanite_kopie(hm), gras[k::len(halme)], 'Strassenraum/GrasNanite',
                      schatten=False, cull=6000)
        a.set_actor_hidden_in_game(True)
    if buchs:
        hn = ism_actor(eas, 'HeckeNanite_Blaetter', nanite_kopie(buchs), hecke_kappen(buchs),
                       'Strassenraum/HeckeNanite', schatten=True)
        for c in hn.get_components_by_class(unreal.HierarchicalInstancedStaticMeshComponent):
            for k in range(c.get_num_materials()):
                c.set_material(k, hmi)
        hn.set_actor_hidden_in_game(True)
    nanite_nutzung(eas, ('Strassenraum/GrasNanite', 'Strassenraum/HeckeNanite'))
    fassaden_details(eas, mats)
    autos_setzen(eas)
    # Randnebel immer bauen (fuer Vergleichsbilder), im Spiel nur sichtbar, wenn in ZUSATZ
    randnebel(eas)
    if 'randnebel' not in ZUSATZ:
        for a in eas.get_all_level_actors():
            if str(a.get_folder_path()) == 'Strassenraum/Nebel':
                a.set_actor_hidden_in_game(True)
    if 'decals' in ZUSATZ:
        decals_setzen(eas)

    # Start: Gehweg Ost vor dem Grundstueck, Blick die Strasse entlang nach Norden
    x, y, z, w = SR['start']
    for a in eas.get_all_level_actors():
        if a.get_actor_label() in ('Start_Reherweg', 'Begehungsfigur'):
            a.set_actor_location(U(x, y, z + 1.0), False, False)
            a.set_actor_rotation(unreal.Rotator(0, 0, -w), False)
    feat_tags(eas)
    les.save_current_level()


def main():
    # Fassaden: Putzstruktur aus Megascans (siehe 04 fassade_aufbauen)
    for name, farbe, r in (('M_Hameln_Fassade', (0.50, 0.46, 0.41), 0.9),
                           ('M_Hameln_Bestand_Fassade', (0.58, 0.56, 0.52), 0.85)):
        fm = unreal.load_asset(f'{MAT}/{name}')
        mel.delete_all_material_expressions(fm)
        P4['PUTZ_UV'][:] = []
        P4['fassade_aufbauen'](fm, farbe, r)
        if P4['PUTZ_UV'] and P4['PUTZ_UV'][1].get('H'):  # echte Putztiefe (Megascans-Hoehenkarte), 4 mm nach innen
            tiefe(fm, P4['PUTZ_UV'][0], P4['PUTZ_UV'][1]['H'], 0.4)
            mel.recompile_material(fm)
        unreal.EditorAssetLibrary.save_loaded_asset(fm, False)
    netz = meshes()
    mats = materialien()
    zuweisen(netz['strassenraum_reherweg'], mats)
    zuweisen(netz['leuchte'], mats)
    zuweisen(netz['schacht'], mats)
    alt = P4['materialien']  # alte Flaechen behalten ihre Materialien; nur Slots neu zuordnen
    for n in ('gelaende_B', 'fahrbahn', 'bordstein', 'gehweg', 'wege'):
        sm = netz.get(n)
        if not sm:
            continue
        for i, s in enumerate(sm.get_editor_property('static_materials')):
            slot = str(s.get_editor_property('material_slot_name')).split('.')[0]
            ziel = {'M_Gelaende_B': 'M_Hameln_Gelaende_B', 'M_Asphalt': 'M_Hameln_Asphalt', 'M_Bordstein': 'M_Hameln_Bordstein',
                    'M_Gehwegpflaster': 'M_Hameln_Gehweg', 'M_Betonpflaster': 'M_Hameln_Wege'}.get(slot)
            if ziel and eal.does_asset_exist(f'{MAT}/{ziel}'):
                sm.set_material(i, unreal.load_asset(f'{MAT}/{ziel}'))
    for sm in netz.values():
        unreal.EditorAssetLibrary.save_loaded_asset(sm, False)
    karte(netz, mats)
    log('Strassenraum fertig')


main()
