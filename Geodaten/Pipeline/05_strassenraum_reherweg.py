"""Schritt 5: Reherweg als trassierter Strassenraum mit Regelquerschnitt (ersetzt die OSM-Flaechen dort).

Aufruf:  "C:\\Program Files\\QGIS 4.2.3\\bin\\python-qgis.bat" 05_strassenraum_reherweg.py
Danach 02 (spart den Korridor aus), 03 (Blender/FBX) und 06 (Unreal) ausfuehren.

Vorbild ist der Bestand (Luftbild DOP20 und Strassenfotos 2023, vor Reherweg 22-26), West nach Ost:
  Zaun/Vorgarten | Gehweg Betonstein 20x10 ~1,6 m | Tiefbord | Gruenstreifen ~2 m mit Strassenbaeumen
  und Leuchten | Rundbord Granit 8 cm Auftritt | Rinne 3 Reihen Granit | Asphalt 5,8 m, Dachprofil 2,5 %
  | Rinne | Parkstreifen Betonpflaster 2 m | Hochbord 12 cm | Gehweg ~1,6 m | Tiefbord | Ligusterhecke

Laengsverlauf: Achse aus OSM, geglaettet (Gauss 10 m), Hoehe aus DGM1 entlang der Achse geglaettet (Gauss 8 m).
Das Gelaende wird an den Strassenraum angeschlossen: die aeusseren Streifen gehen auf die DGM-Hoehe.

Ergebnis in Geodaten/Aufbereitet/meshes:
    strassenraum_reherweg.obj   Flaechen, Borde und Hecke (UV in Metern: u = entlang, v = quer)
    leuchte.obj, schacht.obj    Ausstattung (Ursprung im Fusspunkt)
    strassenraum_reherweg.json  Korridor, Startpunkt, Baeume, Leuchten, Schaechte, Grashalme
"""
import json
import math
import os

import numpy as np
import shapely

import importlib.util
HIER = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location('m02', os.path.join(HIER, '02_meshes_erzeugen.py'))
m02 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(m02)
AUS, MESH, H0 = m02.AUS, m02.MESH, m02.H0

ACHSE = [(-47.7, -54.5), (-47.2, -51.9), (-41.1, -18.1), (-34.6, 15.6), (-28.5, 49.8), (-22.6, 84.2), (-15.7, 121.6)]
Y_VON, Y_BIS = -46.0, 116.0          # Abschnitt (lokale Nordwerte)
DS = 0.5                             # Laengsschritt (m)
rng = np.random.default_rng(22)


def gauss(a, sigma_n):
    k = np.arange(-int(3 * sigma_n), int(3 * sigma_n) + 1)
    w = np.exp(-0.5 * (k / sigma_n) ** 2)
    w /= w.sum()
    p = np.pad(a, (len(k) // 2, len(k) // 2), mode='edge')
    return np.convolve(p, w, mode='valid')


# ----------------------------------------------------------------------------- Querschnitt
# Hoehe relativ zur Achshoehe (m) als Funktion des Querabstands d (Ost positiv)
def asphalt(d):
    return -0.025 * np.abs(d)


Z_RAND = -0.0725                   # Asphaltkante
Z_RINNE = -0.085                   # Tiefpunkt Rinne am Bord
Z_BORD_W = Z_RINNE + 0.08          # Rundbord West, 8 cm Auftritt
Z_PARK_AUSSEN = Z_RINNE + 0.05     # Parkstreifen 2,5 % ansteigend
Z_BORD_O = Z_PARK_AUSSEN + 0.10    # Bord Ost (Foto 081156: niedriger Betonbord), 10 cm

def rand_z(d):
    a = abs(d)
    z = asphalt(d) if a <= 2.90 else Z_RAND + (Z_RINNE - Z_RAND) * (a - 2.90) / 0.30
    return z + 0.004

# Baender: (name, material, d0, d1, Unterteilungen, z(d) relativ) ; z am Aussenrand des Uebergangs = DGM
BAENDER = [
    ('asphalt', 'M_SR_Asphalt', -2.90, 2.90, 12, asphalt),
    ('rinne_w', 'M_SR_Rinne', -3.20, -2.90, 1, lambda d: Z_RAND + (Z_RINNE - Z_RAND) * (-2.90 - d) / 0.30),
    ('rinne_o', 'M_SR_Rinne', 2.90, 3.20, 1, lambda d: Z_RAND + (Z_RINNE - Z_RAND) * (d - 2.90) / 0.30),
    ('park_o', 'M_SR_Parkstreifen', 3.20, 5.20, 4, lambda d: Z_RINNE + 0.025 * (d - 3.20)),
    ('gruen_w', 'M_SR_Gruen', -5.35, -3.35, 4, lambda d: Z_BORD_W - 0.03 + 0.02 * (-3.35 - d)),
    ('gehweg_w', 'M_SR_Gehweg', -7.00, -5.43, 3, lambda d: Z_BORD_W + 0.03 + 0.02 * (-5.43 - d)),
    ('gehweg_o', 'M_SR_Gehweg', 5.35, 6.95, 3, lambda d: Z_BORD_O + 0.02 * (d - 5.35)),
    ('beet_o', 'M_SR_Beet', 7.03, 8.00, 2, lambda d: Z_BORD_O + 0.032 - 0.03 + 0 * d),
    # ausgefranster Asphaltrand ueber den ersten Rinnensteinen (Maskenmaterial, Kante per Rauschen)
    ('asphaltrand_w', 'M_SR_AsphaltRand', -3.08, -2.80, 3, lambda d: rand_z(d)),
    ('asphaltrand_o', 'M_SR_AsphaltRand', 2.80, 3.08, 3, lambda d: rand_z(d)),
]
UEBERGANG = [('rand_w', 'M_SR_Gruen', -8.40, -7.08, 3, -7.08), ('rand_o', 'M_SR_Gruen', 8.00, 9.20, 3, 8.00)]
ZW_GEHWEG_W = Z_BORD_W + 0.03 + 0.02 * 1.57
ZW_GEHWEG_O = Z_BORD_O + 0.02 * 1.60

# Borde als Profil (d, z) von der Strassenseite nach aussen, Fasen 1-2 cm
BORDE = [
    ('bord_w', 'M_SR_Granit', [(-3.20, Z_RINNE), (-3.20, Z_BORD_W - 0.015), (-3.215, Z_BORD_W), (-3.35, Z_BORD_W + 0.002),
                               (-3.35, Z_BORD_W - 0.03)]),
    ('bord_o', 'M_SR_Beton', [(3.20 + 2.0, Z_PARK_AUSSEN), (5.20, Z_BORD_O - 0.015), (5.215, Z_BORD_O),
                               (5.35, Z_BORD_O + 0.002)]),
    ('tiefbord_w1', 'M_SR_Beton', [(-5.35, Z_BORD_W - 0.03 + 0.04), (-5.35, Z_BORD_W + 0.03 - 0.0), (-5.43, Z_BORD_W + 0.03)]),
    ('tiefbord_w2', 'M_SR_Beton', [(-7.00, ZW_GEHWEG_W), (-7.00, ZW_GEHWEG_W + 0.01), (-7.08, ZW_GEHWEG_W + 0.01),
                                   (-7.08, ZW_GEHWEG_W - 0.04)]),
    ('tiefbord_o', 'M_SR_Beton', [(6.95, ZW_GEHWEG_O), (6.95, ZW_GEHWEG_O + 0.008), (7.03, ZW_GEHWEG_O + 0.008),
                                  (7.03, Z_BORD_O + 0.002)]),
]
# Hecke Ost (Fotos 081104/081156: niedriger als der Verteilerkasten, etwa 1,15 m): Koerper 0,85 m breit, 1,05 m hoch, leicht gewoelbt (Blaetter kommen als Instanzen darauf)
HECKE_H = 1.05 / 1.40  # Skalierung der urspruenglich 1,40 m hohen Form
HECKE = ('hecke_o', 'M_SR_Hecke', [(7.15, Z_BORD_O), (7.10, 0.9 * HECKE_H), (7.18, 1.30 * HECKE_H), (7.35, 1.40 * HECKE_H),
                                   (7.75, 1.40 * HECKE_H), (7.92, 1.30 * HECKE_H), (8.00, 0.9 * HECKE_H), (7.95, Z_BORD_O)])


def achse_bauen():
    L = shapely.LineString(ACHSE)
    s_all = np.arange(0, L.length, DS)
    P = np.array([[p.x, p.y] for p in shapely.line_interpolate_point(L, s_all)])
    P[:, 0] = gauss(P[:, 0], 10 / DS)
    P[:, 1] = gauss(P[:, 1], 10 / DS)
    sel = (P[:, 1] >= Y_VON) & (P[:, 1] <= Y_BIS)
    P = P[sel]
    seg = np.linalg.norm(np.diff(P, axis=0), axis=1)
    s = np.concatenate([[0], np.cumsum(seg)])
    T = np.gradient(P, axis=0)
    T /= np.linalg.norm(T, axis=1)[:, None]
    N = np.column_stack([T[:, 1], -T[:, 0]])  # nach Osten
    return s, P, T, N


def main():
    dgm = m02.Raster(os.path.join(AUS, 'gelaende_B.tif'))
    s, P, T, N = achse_bauen()
    zc = gauss(dgm.h(P[:, 0], P[:, 1]) - H0, 8 / DS)
    ns = len(s)
    m02.log(f'Achse {s[-1]:.0f} m, Hoehe {zc.min():.2f} bis {zc.max():.2f} m, Laengsneigung max '
            f'{np.abs(np.gradient(zc, s)).max() * 100:.1f} %')

    def punkt(i, d, zrel):
        x, y = P[i] + d * N[i]
        return [x, y, zc[i] + zrel]

    teile = []

    def band(name, mat, d0, d1, n, zf, aussen=None):
        ds_ = np.linspace(d0, d1, n + 1)
        V, UV = [], []
        for i in range(ns):
            for j, d in enumerate(ds_):
                if aussen is None:
                    z = zf(d)
                    V.append(punkt(i, d, z))
                else:
                    # Uebergang: innen Gehweg-/Heckenhoehe, aussen DGM + 1 cm
                    zi, d_in = zf, aussen
                    x, y = P[i] + d * N[i]
                    zd = dgm.h(x, y) - H0 + 0.01
                    t = abs(d - d_in) / abs(d1 - d0 if d_in == d0 else d0 - d1)
                    t = t * t * (3 - 2 * t)
                    V.append([x, y, (zc[i] + zi) * (1 - t) + zd * t])
                UV.append([s[i], d])
        F = []
        m = len(ds_)
        for i in range(ns - 1):
            for j in range(m - 1):
                a, b, c, e = i * m + j, i * m + j + 1, (i + 1) * m + j + 1, (i + 1) * m + j
                if d1 > d0:
                    F += [[a, b, c], [a, c, e]]
                else:
                    F += [[a, c, b], [a, e, c]]
        teile.append((name, mat, np.array(V), np.array(F), np.array(UV)))

    def profil(name, mat, pts):
        pts = np.array(pts)
        lang = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(pts, axis=0), axis=1))])
        V, UV = [], []
        for i in range(ns):
            for k, (d, z) in enumerate(pts):
                V.append(punkt(i, d, z))
                UV.append([s[i], lang[k]])
        m = len(pts)
        F = []
        west = pts[-1, 0] < pts[0, 0]  # nach Westen laufende Profile: Wicklung umdrehen, Normalen nach oben/aussen
        for i in range(ns - 1):
            for k in range(m - 1):
                a, b, c, e = i * m + k, i * m + k + 1, (i + 1) * m + k + 1, (i + 1) * m + k
                F += [[a, c, b], [a, e, c]] if west else [[a, b, c], [a, c, e]]
        teile.append((name, mat, np.array(V), np.array(F), np.array(UV)))

    for b in BAENDER:
        band(*b)
    band('rand_w', 'M_SR_Gruen', -7.08, -8.40, 3, ZW_GEHWEG_W - 0.04, aussen=-7.08)
    band('rand_o', 'M_SR_Gruen', 8.00, 9.20, 3, Z_BORD_O + 0.002, aussen=8.00)
    for b in BORDE:
        profil(*b)
    profil(*HECKE)
    m02.obj_schreiben(os.path.join(MESH, 'strassenraum_reherweg.obj'), teile)

    # Korridor (fuer 02: dort Gelaende und alte Strassenflaechen aussparen)
    links = np.array([P[i] - 8.40 * N[i] for i in range(ns)])
    rechts = np.array([P[i] + 9.20 * N[i] for i in range(ns)])
    korridor = shapely.Polygon(np.concatenate([links, rechts[::-1]]))

    def welt(i, d, zrel):
        x, y, z = punkt(i, d, zrel)
        return [round(x, 3), round(y, 3), round(z, 3)]

    def yaw(i):
        return math.degrees(math.atan2(T[i, 1], T[i, 0]))

    # Baeume im Gruenstreifen West alle ~9 m, Leuchten zwischen den Baeumen, Schaechte in Fahrbahnmitte
    baeume, leuchten, schaechte = [], [], []
    for sb in np.arange(4.0, s[-1] - 2, 9.0):
        i = int(np.searchsorted(s, sb + rng.uniform(-0.8, 0.8)))
        baeume.append(welt(i, -4.35 + rng.uniform(-0.15, 0.15), Z_BORD_W - 0.03) + [round(rng.uniform(0, 360), 1)])
    # Ostseite (Fotos 081156, 093432): einzelne Baeume im Parkstreifen, dazwischen Parkbuchten
    baeume_o = []
    for sb in np.arange(10.0, s[-1] - 2, 18.0):
        i = int(np.searchsorted(s, sb + rng.uniform(-1.0, 1.0)))
        baeume_o.append(welt(i, 4.55, Z_RINNE + 0.025 * 1.35) + [round(rng.uniform(0, 360), 1)])
    autos = []
    for k, sa in enumerate(np.arange(16.5, s[-1] - 6, 18.0)):
        if k % 3 == 2:
            continue  # nicht jede Bucht belegt
        i = int(np.searchsorted(s, sa + rng.uniform(-1.0, 1.0)))
        autos.append(welt(i, 4.25, Z_RINNE + 0.025 * 1.05) + [round(yaw(i) + (180 if rng.uniform() < 0.5 else 0), 1)])
    baeume += baeume_o
    for sl in np.arange(17.0, s[-1] - 2, 31.0):
        i = int(np.searchsorted(s, sl))
        leuchten.append(welt(i, -3.75, Z_BORD_W - 0.03) + [round(yaw(i) - 90, 1)])  # Ausleger nach Osten zur Fahrbahn
    for sm in np.arange(11.0, s[-1] - 2, 37.0):
        i = int(np.searchsorted(s, sm))
        schaechte.append(welt(i, rng.uniform(-0.3, 0.3), 0.002) + [round(rng.uniform(0, 360), 1)])

    # Rasen bis an die Haeuser: alles ausser Gebaeuden, Wegen, Strasse und Gehwegen (+30 cm Rand)
    frei_nicht = shapely.buffer(shapely.union_all([m02.lesen(n) for n in ('gebaeude', 'hof', 'gehweg', 'strasse', 'fahrbahn')]), 0.3)
    shapely.prepare(frei_nicht)
    # Grashalme: Gruenstreifen, Raender (dichter zur Mitte, ausgedünnt an Kanten), Abstand zu Baumscheiben
    gras = []
    for d0, d1, dichte, zf in ((-5.30, -3.40, 70, lambda d: Z_BORD_W - 0.03 + 0.02 * (-3.35 - d)),
                               (-8.30, -7.12, 50, None), (8.05, 9.15, 50, None),
                               (-20.0, -8.30, 22, None), (9.15, 20.0, 22, None)):
        n = int((d1 - d0) * s[-1] * dichte)
        su = rng.uniform(0, s[-1], n)
        du = rng.uniform(d0, d1, n)
        ii = np.clip(np.searchsorted(s, su), 0, ns - 1)
        for i, d, sv in zip(ii, du, su):
            # stufenlos entlang der Achse (nicht auf die 0,5-m-Stuetzstellen gerastet -> keine Streifen)
            x, y = P[i] + (sv - s[i]) * T[i] + d * N[i]
            if any(math.hypot(bx - x, by - y) < 0.55 for bx, by, *_ in baeume):
                continue
            if abs(d) > 9.1 and shapely.contains_xy(frei_nicht, x, y):
                continue
            if zf is None:
                z = dgm.h(x, y) - H0 - 0.03  # Naeherung, Halme stecken ein paar cm im Boden
            else:
                z = zc[i] + zf(d) - 0.02
            gras.append([round(float(x), 2), round(float(y), 2), round(float(z), 3), round(rng.uniform(0, 360)),
                         round(rng.uniform(0.7, 1.15), 2)])
    # Verteilerkasten (Foto 081156): parallel zum Weg, Front buendig mit der Gehweg-Hinterkante, Ruecken in der Heckenlinie
    ik = int(np.argmin(np.abs(P[:, 1] - 10.0)))
    ik = int(np.searchsorted(s, s[ik] + 6.0))
    kasten = welt(ik, 6.95 + 0.45, Z_BORD_O + 0.032) + [round(yaw(ik), 1)]
    # Blaetter auf die Hecke: Buchs-Instanzen auf Oberseite und Flanken
    hecke = []
    for sh in np.arange(0.3, s[-1] - 0.3, 0.30):
        i = int(np.searchsorted(s, sh))
        for d, h in ((7.10, 0.12), (7.10, 0.40), (7.10, 0.70), (7.12, 1.00), (7.20, 1.28), (7.45, 1.38), (7.70, 1.38),
                     (7.92, 1.28), (7.98, 0.95), (7.98, 0.55), (7.98, 0.15)):
            h = h * HECKE_H
            if abs(s[i] - s[ik]) < 1.45 and d < 7.9:
                continue  # Platz fuer den Kasten
            hecke.append(welt(i, d + rng.uniform(-0.05, 0.05), Z_BORD_O + h + rng.uniform(-0.05, 0.05))
                         + [round(rng.uniform(0, 360)), round(rng.uniform(0.9, 1.3), 2)])

    # Start: Gehweg Ost vor dem Grundstueck, Blick nach Norden die Strasse entlang
    i0 = int(np.argmin(np.abs(P[:, 1] - 10.0)))
    start = welt(i0, 6.15, Z_BORD_O + 0.05) + [round(yaw(i0), 1)]

    json.dump({
        'korridor': [[round(x, 3), round(y, 3)] for x, y in korridor.exterior.coords],
        'start': start, 'baeume': baeume, 'leuchten': leuchten, 'schaechte': schaechte,
        'gras': gras, 'hecke': hecke, 'autos': autos, 'kasten': kasten,
        'achse': [[round(P[i, 0], 3), round(P[i, 1], 3), round(N[i, 0], 5), round(N[i, 1], 5), round(zc[i], 3)] for i in range(0, ns, 2)],
        'winkel': 'lokal: Grad von Ost gegen den Uhrzeigersinn (Nord = 90); Unreal-Yaw = -Winkel',
        'quelle': 'Querschnitt nach Luftbild DOP20 (c) GeoBasis-DE/LGLN 2026 und Strassenfotos; Achse (c) OSM ODbL',
    }, open(os.path.join(MESH, 'strassenraum_reherweg.json'), 'w'), indent=0)
    m02.log(f'Baeume {len(baeume)}, Leuchten {len(leuchten)}, Schaechte {len(schaechte)}, Halme {len(gras)}, '
            f'Heckenblaetter {len(hecke)}')

    leuchte_und_schacht()


def zylinder(r0, r1, z0, z1, n=16, mat='M_SR_Mast'):
    a = np.linspace(0, 2 * np.pi, n, endpoint=False)
    V = np.concatenate([np.column_stack([r0 * np.cos(a), r0 * np.sin(a), np.full(n, z0)]),
                        np.column_stack([r1 * np.cos(a), r1 * np.sin(a), np.full(n, z1)])])
    F = []
    for k in range(n):
        k1 = (k + 1) % n
        F += [[k, k1, n + k1], [k, n + k1, n + k]]
    UV = np.column_stack([np.tile(a / (2 * np.pi), 2), V[:, 2]])
    return V, np.array(F), UV


def kasten(x0, x1, y0, y1, z0, z1):
    V = np.array([[x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0],
                  [x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1]], float)
    F = np.array([[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7], [0, 1, 5], [0, 5, 4], [1, 2, 6], [1, 6, 5],
                  [2, 3, 7], [2, 7, 6], [3, 0, 4], [3, 4, 7]])
    return V, F, V[:, :2]


def leuchte_und_schacht():
    # Mastleuchte 5 m, konisch, kurzer Ausleger in +x, flacher LED-Kopf
    mast = zylinder(0.065, 0.045, -0.3, 5.0)
    fuss = zylinder(0.09, 0.08, -0.3, 0.35, mat='M_SR_Mast')
    arm_V, arm_F, arm_UV = kasten(0.0, 0.55, -0.025, 0.025, 4.92, 4.97)
    kopf_V, kopf_F, kopf_UV = kasten(0.35, 0.95, -0.13, 0.13, 4.88, 4.98)
    glas_V, glas_F, glas_UV = kasten(0.40, 0.90, -0.10, 0.10, 4.875, 4.882)
    m02.obj_schreiben(os.path.join(MESH, 'leuchte.obj'), [
        ('mast', 'M_SR_Mast', *mast), ('fuss', 'M_SR_Mast', *fuss), ('arm', 'M_SR_Mast', arm_V, arm_F, arm_UV),
        ('kopf', 'M_SR_Mast', kopf_V, kopf_F, kopf_UV), ('glas', 'M_SR_Leuchtglas', glas_V, glas_F, glas_UV)])
    # Schachtdeckel D 0,62 m, 1 cm hoch mit Fase, UV 0..1 ueber den Deckel
    n = 48
    a = np.linspace(0, 2 * np.pi, n, endpoint=False)
    V = [[0, 0, 0.004]]
    for r, z in ((0.31, 0.004), (0.325, 0.0), (0.33, -0.02)):
        V += [[r * math.cos(t), r * math.sin(t), z] for t in a]
    V = np.array(V)
    F = []
    for k in range(n):
        k1 = (k + 1) % n
        F.append([0, 1 + k, 1 + k1])
        for ring in (0, 1):
            o0, o1 = 1 + ring * n, 1 + (ring + 1) * n
            F += [[o0 + k, o1 + k, o1 + k1], [o0 + k, o1 + k1, o0 + k1]]
    UV = V[:, :2] / 0.66 + 0.5
    m02.obj_schreiben(os.path.join(MESH, 'schacht.obj'), [('schacht', 'M_SR_Schacht', V, np.array(F), UV)])


if __name__ == '__main__':
    main()
