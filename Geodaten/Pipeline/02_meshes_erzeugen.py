"""Schritt 2: Gelaende- und Strassenflaechen als Meshes (OBJ) in lokalen Koordinaten.

Aufruf:  "C:\\Program Files\\QGIS 4.2.3\\bin\\python-qgis.bat" 02_meshes_erzeugen.py

Koordinaten: x = Ost - E0, y = Nord - N0, z = Hoehe - H0, Meter. Blender (Z oben) liest das direkt,
der FBX-Export nach Unreal spiegelt y, damit Unreal-Y nach Sueden zeigt.

Ergebnis in Geodaten/Aufbereitet/meshes:
    gelaende_B.obj   1-m-Gitter Zone B, unter Fahrbahn und Hochbord ausgespart, mit Schuerze am Rand
    gelaende_C.obj   4-m-Gitter Zone C ohne Zone B, Rand zu B wasserdicht, UV auf ortho_C.jpg
    fahrbahn.obj     Asphalt, 2 cm ueber Gelaende
    bordstein.obj    18 cm breiter Bordstein entlang der Fahrbahn, 13 cm hoch, mit Ansichtsflaeche
    gehweg.obj       Gehwege im Strassenraum, 12 cm hoch, mit Kante
    wege.obj         Hof-, Park- und Fusswege ohne Hochbord, 3 cm ueber Gelaende
    gruenstreifen.obj (nur Information, liegt auf Gelaendehoehe)
"""
import json
import os

import numpy as np
import shapely
from osgeo import gdal, ogr
from shapely import wkb

gdal.UseExceptions()
HIER = os.path.dirname(os.path.abspath(__file__))
AUS = os.path.normpath(os.path.join(HIER, '..', 'Aufbereitet'))
MESH = os.path.join(AUS, 'meshes')
os.makedirs(MESH, exist_ok=True)

U = json.load(open(os.path.join(AUS, 'ursprung.json'), encoding='utf-8'))
E0, N0, H0 = U['E0'], U['N0'], U['H0']

# Hoehen relativ zum Gelaende (m)
H_FAHRBAHN = 0.02
H_GEHWEG = 0.12
H_BORD = 0.13
H_WEG = 0.03
BORD_BREITE = 0.18


def log(*a):
    print(*a, flush=True)


# ----------------------------------------------------------------------------- Gelaende
class Raster:
    def __init__(self, pfad):
        ds = gdal.Open(pfad)
        self.a = ds.ReadAsArray().astype(np.float64)
        gt = ds.GetGeoTransform()
        # Pixelmitten = Gitterknoten
        self.x0 = gt[0] + gt[1] / 2 - E0
        self.y0 = gt[3] + gt[5] / 2 - N0
        self.d = gt[1]

    def h(self, x, y):
        """bilinear, x/y lokal"""
        c = (np.asarray(x) - self.x0) / self.d
        r = (self.y0 - np.asarray(y)) / self.d
        c = np.clip(c, 0, self.a.shape[1] - 1.000001)
        r = np.clip(r, 0, self.a.shape[0] - 1.000001)
        c0, r0 = np.floor(c).astype(int), np.floor(r).astype(int)
        fc, fr = c - c0, r - r0
        a = self.a
        return ((a[r0, c0] * (1 - fc) + a[r0, c0 + 1] * fc) * (1 - fr)
                + (a[r0 + 1, c0] * (1 - fc) + a[r0 + 1, c0 + 1] * fc) * fr)


def obj_schreiben(pfad, teile):
    """teile: Liste (name, material, V (n,3), F (m,3|4) 0-basiert, UV (n,2) oder None)"""
    with open(pfad, 'w', encoding='utf-8') as fh:
        fh.write('# Reherweg Hameln, (c) GeoBasis-DE/LGLN 2026 CC BY 4.0, (c) OpenStreetMap-Mitwirkende ODbL\n')
        basis = 0
        for name, mat, V, F, UV in teile:
            if len(V) == 0:
                continue
            fh.write(f'o {name}\nusemtl {mat}\n')
            np.savetxt(fh, V, fmt='v %.3f %.3f %.3f')
            if UV is not None:
                np.savetxt(fh, UV, fmt='vt %.6f %.6f')
            F1 = F + 1 + basis
            if UV is not None:
                fmt = ' '.join(['%d/%d'] * F.shape[1])
                F1 = np.repeat(F1, 2, axis=1)
            else:
                fmt = ' '.join(['%d'] * F.shape[1])
            np.savetxt(fh, F1, fmt='f ' + fmt)
            basis += len(V)
    log(f'  {os.path.basename(pfad)}: {sum(len(t[2]) for t in teile)} Punkte, {sum(len(t[3]) for t in teile)} Flaechen')


def gitter(nx, ny, x0, y0, d):
    xs = x0 + np.arange(nx) * d
    ys = y0 - np.arange(ny) * d
    X, Y = np.meshgrid(xs, ys)
    return X, Y


def gitter_flaechen(nx, ny, behalten):
    """Quads (r,c) -> zwei Dreiecke, behalten: bool (ny-1, nx-1)"""
    r, c = np.nonzero(behalten)
    i00 = r * nx + c
    i01 = i00 + 1
    i10 = i00 + nx
    i11 = i10 + 1
    # Reihen laufen nach Sueden: (i10, i11, i01) ist gegen den Uhrzeigersinn von oben
    t1 = np.stack([i00, i10, i11], 1)
    t2 = np.stack([i00, i11, i01], 1)
    return np.concatenate([t1, t2])


def kompakt(V, F, UV=None):
    benutzt = np.unique(F)
    neu = -np.ones(len(V), dtype=np.int64)
    neu[benutzt] = np.arange(len(benutzt))
    return V[benutzt], neu[F], (UV[benutzt] if UV is not None else None)


# ----------------------------------------------------------------------------- Flaechen
def lesen(name):
    ds = ogr.Open(os.path.join(AUS, 'flaechen_B.gpkg'))
    lyr = ds.GetLayerByName(name)
    geoms = [wkb.loads(bytes(f.GetGeometryRef().ExportToWkb())) for f in lyr]
    g = shapely.union_all(geoms) if geoms else shapely.Polygon()
    return shapely.transform(g, lambda c: c - np.array([E0, N0]))


def bereinigen(g, toleranz=0.05, min_flaeche=0.5):
    g = shapely.make_valid(shapely.simplify(g, toleranz, preserve_topology=True))
    teile = [p for p in shapely.get_parts(g) if isinstance(p, shapely.Polygon) and p.area >= min_flaeche]
    if not teile:
        return shapely.MultiPolygon()
    return shapely.orient_polygons(shapely.MultiPolygon(teile), exterior_cw=False)


def triangulieren(g, zelle=1.0):
    """Zerlegt in 1-m-Zellen (passend zum DGM), trianguliert jede Zelle constrained."""
    if g.is_empty:
        return np.zeros((0, 3)), np.zeros((0, 3), dtype=np.int64)
    xmin, ymin, xmax, ymax = g.bounds
    xs = np.arange(np.floor(xmin / zelle) * zelle, xmax, zelle)
    ys = np.arange(np.floor(ymin / zelle) * zelle, ymax, zelle)
    X, Y = np.meshgrid(xs, ys)
    zellen = shapely.box(X.ravel(), Y.ravel(), X.ravel() + zelle, Y.ravel() + zelle)
    shapely.prepare(g)
    zellen = zellen[shapely.intersects(g, zellen)]
    stuecke = shapely.intersection(zellen, g, grid_size=0.001)
    stuecke = stuecke[~shapely.is_empty(stuecke)]
    tris = shapely.get_parts(shapely.constrained_delaunay_triangles(stuecke))
    tris = tris[shapely.area(tris) > 1e-6]
    ring = shapely.get_coordinates(shapely.get_exterior_ring(tris)).reshape(-1, 4, 2)[:, :3, :]
    P = np.round(ring.reshape(-1, 2), 3)
    V, inv = np.unique(P, axis=0, return_inverse=True)
    F = inv.reshape(-1, 3)
    # nach oben ausrichten
    a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    kreuz = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
    F[kreuz < 0] = F[kreuz < 0][:, ::-1]
    return V, F


def schuerze(g, dgm, oben, unten=-0.06, schritt=1.0):
    """Senkrechte Kanten entlang aller Ringe, Normale nach aussen (Ringe sind ausgerichtet)."""
    Vs, Fs = [], []
    basis = 0
    for p in shapely.get_parts(g):
        for r in [p.exterior] + list(p.interiors):
            r = shapely.segmentize(r, schritt)
            c = np.asarray(r.coords)[:, :2]
            n = len(c)
            if n < 3:
                continue
            h = dgm.h(c[:, 0], c[:, 1]) - H0
            top = np.column_stack([c, h + oben])
            bot = np.column_stack([c, h + unten])
            Vs.append(np.concatenate([top, bot]))
            i = np.arange(n - 1)
            Fs.append(np.stack([basis + i, basis + n + i, basis + n + i + 1, basis + i + 1], 1))
            basis += 2 * n
    if not Vs:
        return np.zeros((0, 3)), np.zeros((0, 4), dtype=np.int64)
    return np.concatenate(Vs), np.concatenate(Fs)


def flaeche_mesh(name, mat, g, dgm, hoehe, kante_mat=None, kante_unten=-0.06):
    V2, F = triangulieren(g)
    V = np.column_stack([V2, dgm.h(V2[:, 0], V2[:, 1]) - H0 + hoehe]) if len(V2) else np.zeros((0, 3))
    teile = [(name, mat, V, F, None)]
    if kante_mat:
        Vk, Fk = schuerze(g, dgm, hoehe, kante_unten)
        teile.append((name + '_kante', kante_mat, Vk, Fk, None))
    obj_schreiben(os.path.join(MESH, name + '.obj'), teile)


def main():
    dgm_b = Raster(os.path.join(AUS, 'gelaende_B.tif'))
    dgm_c = Raster(os.path.join(AUS, 'gelaende_C.tif'))

    log('Flaechen lesen')
    fahrbahn = bereinigen(lesen('fahrbahn'))
    strasse = lesen('strasse')
    gehweg_alle = lesen('gehweg')
    hof = lesen('hof')
    gruen = bereinigen(lesen('gruenstreifen'))
    gebaeude = lesen('gebaeude')

    # Trassierter Strassenraum aus Schritt 5: dort alte OSM-Flaechen und Gelaende aussparen
    korr_pfad = os.path.join(MESH, "strassenraum_reherweg.json")
    korridor = shapely.Polygon(json.load(open(korr_pfad))["korridor"]) if os.path.exists(korr_pfad) else shapely.Polygon()
    fahrbahn = shapely.difference(fahrbahn, korridor)

    bord_ring = shapely.difference(shapely.buffer(fahrbahn, BORD_BREITE, join_style='mitre'), fahrbahn)
    gehweg_hoch = shapely.intersection(gehweg_alle, shapely.buffer(strasse, 0.3))
    bord = bereinigen(shapely.intersection(bord_ring, shapely.buffer(gehweg_hoch, 0.05)), min_flaeche=0.05)
    gehweg_hoch = bereinigen(shapely.difference(gehweg_hoch, shapely.buffer(bord, 0.01)))
    wege = bereinigen(shapely.difference(shapely.union(shapely.difference(gehweg_alle, strasse), hof),
                                         shapely.union_all([fahrbahn, gehweg_hoch, bord, gebaeude])))
    bord = bereinigen(shapely.difference(bord, korridor), min_flaeche=0.05)
    gehweg_hoch = bereinigen(shapely.difference(gehweg_hoch, korridor))
    wege = bereinigen(shapely.difference(wege, korridor))
    for n, g in (('fahrbahn', fahrbahn), ('bordstein', bord), ('gehweg', gehweg_hoch), ('wege', wege), ('gruen', gruen)):
        log(f'  {n:10s} {g.area:9.0f} m2')

    log('Meshes schreiben')
    flaeche_mesh('fahrbahn', 'M_Asphalt', fahrbahn, dgm_b, H_FAHRBAHN, 'M_Asphalt', -0.08)
    flaeche_mesh('bordstein', 'M_Bordstein', bord, dgm_b, H_BORD, 'M_Bordstein', -0.05)
    flaeche_mesh('gehweg', 'M_Gehwegpflaster', gehweg_hoch, dgm_b, H_GEHWEG, 'M_Bordstein', -0.05)
    flaeche_mesh('wege', 'M_Betonpflaster', wege, dgm_b, H_WEG, 'M_Betonpflaster', -0.08)

    # Gelaende B: Quads unter Fahrbahn/Gehweg/Bord entfernen, wenn sicher bedeckt
    ny, nx = dgm_b.a.shape
    a = dgm_b.a.copy()
    # Rand wasserdicht zu C: Zwischenknoten linear zwischen den 4-m-Knoten
    for kante in (a[0, :], a[-1, :], a[:, 0], a[:, -1]):
        k = np.arange(len(kante))
        stuetz = k[::4]
        kante[:] = np.interp(k, stuetz, kante[stuetz])
    dgm_b.a = a
    X, Y = gitter(nx, ny, dgm_b.x0, dgm_b.y0, 1.0)
    V = np.column_stack([X.ravel(), Y.ravel(), a.ravel() - H0])
    UV = np.column_stack([(X.ravel() + 300) / 600, (Y.ravel() + 300) / 600])
    bedeckt = shapely.union(shapely.buffer(shapely.union_all([fahrbahn, gehweg_hoch, bord]), -0.6),
                            shapely.buffer(korridor, -0.6))
    mx, my = X[:-1, :-1] + 0.5, Y[:-1, :-1] - 0.5
    weg = shapely.contains_xy(bedeckt, mx.ravel(), my.ravel()).reshape(mx.shape) if not bedeckt.is_empty else np.zeros(mx.shape, bool)
    F = gitter_flaechen(nx, ny, ~weg)
    Vk, Fk, UVk = kompakt(V, F, UV)
    rand_V, rand_F = schuerze(shapely.orient_polygons(shapely.box(-300, -300, 300, 300), exterior_cw=False),
                              dgm_b, 0.0, -1.0, 1.0)
    obj_schreiben(os.path.join(MESH, 'gelaende_B.obj'),
                  [('gelaende_B', 'M_Gelaende_B', Vk, Fk, UVk), ('gelaende_B_rand', 'M_Gelaende_B', rand_V, rand_F, None)])
    log(f'  Gelaende B: {weg.sum()} Quads unter Strassen ausgespart')

    # Gelaende C ohne B, Hoehen innerhalb B aus B (gleiche Knoten)
    ny, nx = dgm_c.a.shape
    X, Y = gitter(nx, ny, dgm_c.x0, dgm_c.y0, 4.0)
    Z = dgm_c.a.copy()
    inb = (np.abs(X) <= 300) & (np.abs(Y) <= 300)
    Z[inb] = dgm_b.h(X[inb], Y[inb])
    V = np.column_stack([X.ravel(), Y.ravel(), Z.ravel() - H0])
    UV = np.column_stack([(X.ravel() + 1000) / 2000, (Y.ravel() + 1000) / 2000])
    mx, my = X[:-1, :-1] + 2, Y[:-1, :-1] - 2
    F = gitter_flaechen(nx, ny, ~((np.abs(mx) < 300) & (np.abs(my) < 300)))
    V, F, UV = kompakt(V, F, UV)
    obj_schreiben(os.path.join(MESH, 'gelaende_C.obj'), [('gelaende_C', 'M_Gelaende_C', V, F, UV)])
    log('Fertig:', MESH)


if __name__ == '__main__':
    main()
