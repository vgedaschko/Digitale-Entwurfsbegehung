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
          detail='asphalt', detail_m=0.6, aufhellen=1.0):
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


def fab_belag(name, kennung, kachel_m, ton=(1, 1, 1), dreh=0.0, laub=0.0, rauh_mul=1.0):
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
    mel.recompile_material(m)
    unreal.EditorAssetLibrary.save_loaded_asset(m, False)
    return m


DETAIL = {}


def materialien():
    asph, _ = P4['asphalt_satz']()
    DETAIL['asphalt'] = asph
    DETAIL['laub'] = fab_satz('vetladiaw')
    gehweg = fab_belag('M_SR_Gehweg', 'vl0fceco', 2.0, ton=(0.58, 0.57, 0.55), laub=0.0)
    rinne = fab_belag('M_SR_Rinne', 'thsnbf3k', 1.0, ton=(0.55, 0.54, 0.52), laub=0.0)
    park = fab_belag('M_SR_Parkstreifen', 'vl0fceco', 2.0, ton=(0.48, 0.47, 0.46), dreh=90, laub=0.0)
    mats = {
        'M_SR_Asphalt': asphalt_mat(),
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
        'M_SR_Granit': belag('M_SR_Granit', (1.0, 5.0), 0.004, 0.0, (0.47, 0.46, 0.45), 0.08, (0.14, 0.13, 0.12), 0.65,
                             fase=0.004, korn=0.9, detail_m=0.35),
        # Tiefborde Beton 1 m
        'M_SR_Beton': belag('M_SR_Beton', (1.0, 5.0), 0.004, 0.0, (0.50, 0.49, 0.47), 0.05, (0.18, 0.17, 0.16), 0.85,
                            fase=0.004, korn=0.6, detail_m=0.5),
        'M_SR_Gruen': boden_mat('M_SR_Gruen', 0.75, (0.85, 0.88, 0.80)),
        'M_SR_Beet': boden_mat('M_SR_Beet', 0.15, (0.75, 0.72, 0.68)),
        'M_SR_Hecke': einfach('M_SR_Hecke', (0.04, 0.07, 0.025), 0.9),
        'M_SR_Mast': einfach('M_SR_Mast', (0.30, 0.31, 0.32), 0.45, metall=0.7, zweiseitig=True),
        'M_SR_Leuchtglas': einfach('M_SR_Leuchtglas', (0.85, 0.85, 0.82), 0.2, zweiseitig=True),
        'M_SR_Schacht': schacht_mat(),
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


def ism_actor(eas, label, mesh, instanzen, ordner, schatten=True, cull=None):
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
    sanft(c, 2500)
    if cull:
        c.set_editor_property('instance_end_cull_distance', cull)
    c.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
    ts = [unreal.Transform(U(x, y, z), unreal.Rotator(0, 0, -yaw), unreal.Vector(s, s, s)) for x, y, z, yaw, s in instanzen]
    c.add_instances(ts, False, True)
    return a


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


def karte(netz):
    les = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
    les.load_level(KARTE)
    eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    korr = SR['korridor']
    # alte Eintraege dieses Schritts entfernen (wiederholbar)
    weg, behalten = 0, []
    for a in eas.get_all_level_actors():
        f = str(a.get_folder_path())
        if f.startswith('Strassenraum'):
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
        sx, sy, sz, sw = SR['start']
        nx, ny = math.cos(math.radians(sw - 90)), math.sin(math.radians(sw - 90))  # nach Osten (Hecke)
        tx, ty = math.cos(math.radians(sw)), math.sin(math.radians(sw))
        kx, ky = sx + nx * 0.6 + tx * 6.0, sy + ny * 0.6 + ty * 6.0
        setzen(kasten, U(kx, ky, sz), -(sw + 90), 'Verteilerkasten', 'Strassenraum/Ausstattung')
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
        h = rnd.uniform(1500, 1900)
        sk = h / mh
        if skelett:
            a = eas.spawn_actor_from_class(unreal.SkeletalMeshActor, U(x, y, z - 0.1), unreal.Rotator(0, 0, w))
            a.skeletal_mesh_component.set_skeletal_mesh_asset(netz_b)
        else:
            a = eas.spawn_actor_from_class(unreal.StaticMeshActor, U(x, y, z - 0.1), unreal.Rotator(0, 0, w))
            a.static_mesh_component.set_static_mesh(netz_b)
        a.set_actor_scale3d(unreal.Vector(sk, sk, sk))
        if not skelett:
            sanft(a.static_mesh_component, 4000)
        a.set_actor_label(f'Strassenbaum_{n:02d}')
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
        ism_actor(eas, 'Hecke_Blaetter', buchs, SR['hecke'], 'Strassenraum/Hecke', schatten=True)
    log('Halme', len(gras), 'Heckenblaetter', len(SR['hecke']), 'Buchs', buchs)

    # Start: Gehweg Ost vor dem Grundstueck, Blick die Strasse entlang nach Norden
    x, y, z, w = SR['start']
    for a in eas.get_all_level_actors():
        if a.get_actor_label() in ('Start_Reherweg', 'Begehungsfigur'):
            a.set_actor_location(U(x, y, z + 1.0), False, False)
            a.set_actor_rotation(unreal.Rotator(0, 0, -w), False)
    les.save_current_level()


def main():
    # Fassaden: Putzstruktur aus Megascans (siehe 04 fassade_aufbauen)
    for name, farbe, r in (('M_Hameln_Fassade', (0.50, 0.46, 0.41), 0.9),
                           ('M_Hameln_Bestand_Fassade', (0.58, 0.56, 0.52), 0.85)):
        fm = unreal.load_asset(f'{MAT}/{name}')
        mel.delete_all_material_expressions(fm)
        P4['fassade_aufbauen'](fm, farbe, r)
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
    karte(netz)
    log('Strassenraum fertig')


main()
