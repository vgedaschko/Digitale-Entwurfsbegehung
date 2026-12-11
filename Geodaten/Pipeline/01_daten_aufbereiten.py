"""Schritt 1 der Geodaten-Pipeline: LGLN- und OSM-Rohdaten fuer Reherweg Hameln aufbereiten.

Aufruf (QGIS-Python mit GDAL, numpy, scipy):
    "C:\\Program Files\\QGIS 4.2.3\\bin\\python-qgis.bat" 01_daten_aufbereiten.py

Ergebnis in Geodaten/Aufbereitet:
    ursprung.json        Nullpunkt und Zonen (ETRS89/UTM32, Hoehen in m NHN)
    gelaende_B.tif       DGM1 Zone B, 1 m, Gitterpunkte inkl. Rand (601 x 601)
    gelaende_C.tif       DGM1 Zone C, 4 m (501 x 501)
    ortho_B.jpg          DOP20 vom 09.03.2025, Zone B, 0,2 m (3000 x 3000)
    ortho_C.jpg          DOP20, Zone C, 0,5 m (4000 x 4000)
    boden_B.png          Flaechenmasken Zone B, 0,2 m: R Asphalt, G Pflaster, B Waldboden/Erde (Kies folgt in Zone A)
    flaechen_B.gpkg      Fahrbahn, Gehweg, Hofflaechen, Gruen als Polygone (fuer Bordsteine in Blender)
    gebaeude_lod2.json   LoD2-Gebaeude Zone C mit Dach-, Wand- und Bodenflaechen in lokalen Koordinaten
    baeume.csv           Baumstandorte aus DOM1 - DGM1 mit Hoehe und Kronenradius (Zone B)

Quellen: (c) GeoBasis-DE/LGLN 2026, CC BY 4.0; (c) OpenStreetMap-Mitwirkende, ODbL.
"""
import csv
import glob
import json
import math
import os
import xml.etree.ElementTree as ET

import numpy as np
from osgeo import gdal, ogr, osr
from scipy import ndimage

gdal.UseExceptions()
ogr.UseExceptions()

HIER = os.path.dirname(os.path.abspath(__file__))
ROH = os.path.normpath(os.path.join(HIER, '..', 'Rohdaten'))
AUS = os.path.normpath(os.path.join(HIER, '..', 'Aufbereitet'))
os.makedirs(AUS, exist_ok=True)

# Nullpunkt am Grundstueck (Konzept: etwa E 523 300, N 5 774 800)
E0, N0 = 523300.0, 5774800.0
# Zonen als achsparallele Rechtecke (xmin, ymin, xmax, ymax) in UTM
ZONE_A = (523235.0, 5774745.0, 523385.0, 5774895.0)       # 150 x 150 m Grundstueck
ZONE_B = (E0 - 300, N0 - 300, E0 + 300, N0 + 300)          # 600 x 600 m Quartier
ZONE_C = (E0 - 1000, N0 - 1000, E0 + 1000, N0 + 1000)      # 2 x 2 km Kulisse
# Zielgebaeude Reherweg 22, 24, 26 (ALKIS-Objektkennungen)
ZIEL_ALKIS = {'DENIAL4200004yNJ', 'DENIAL4200004wVH'}

UTM = osr.SpatialReference()
UTM.ImportFromEPSG(25832)
UTM.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)


def log(*a):
    print(*a, flush=True)


# ----------------------------------------------------------------------------- Raster
def mosaik(muster, name):
    dateien = sorted(glob.glob(os.path.join(ROH, muster)))
    if not dateien:
        raise SystemExit(f'Keine Dateien fuer {muster}')
    vrt = os.path.join(AUS, name + '.vrt')
    gdal.BuildVRT(vrt, dateien)
    return vrt


def zuschneiden(vrt, zone, pixel, ziel, resampling='bilinear', knoten=True, **kw):
    """Schneidet auf die Zone zu. knoten=True: Pixelmitten liegen auf den Gitterpunkten inkl. Rand."""
    xmin, ymin, xmax, ymax = zone
    if knoten:
        xmin, ymin, xmax, ymax = xmin - pixel / 2, ymin - pixel / 2, xmax + pixel / 2, ymax + pixel / 2
    gdal.Warp(ziel, vrt, outputBounds=(xmin, ymin, xmax, ymax), xRes=pixel, yRes=pixel,
              resampleAlg=resampling, dstSRS='EPSG:25832', **kw)
    return ziel


def gelaende():
    dgm = mosaik('dgm1/*.tif', 'dgm1')
    dom = mosaik('dom1/*.tif', 'dom1')
    b = zuschneiden(dgm, ZONE_B, 1.0, os.path.join(AUS, 'gelaende_B.tif'))
    c = zuschneiden(dgm, ZONE_C, 4.0, os.path.join(AUS, 'gelaende_C.tif'), resampling='average')
    zuschneiden(dom, ZONE_B, 1.0, os.path.join(AUS, 'oberflaeche_B.tif'))
    hb = gdal.Open(b).ReadAsArray()
    hc = gdal.Open(c).ReadAsArray()
    log(f'Gelaende B {hb.shape}: {hb.min():.2f} bis {hb.max():.2f} m NHN')
    log(f'Gelaende C {hc.shape}: {hc.min():.2f} bis {hc.max():.2f} m NHN')
    # Hoehe am Nullpunkt
    h0 = float(hb[300, 300])
    return h0, float(hc.min()), float(hc.max())


def orthophoto():
    dop = mosaik('dop20/*2025-03-09.tif', 'dop20')
    zuschneiden(dop, ZONE_B, 0.2, os.path.join(AUS, 'ortho_B.jpg'), resampling='cubic', knoten=False,
                format='JPEG', creationOptions=['QUALITY=92'])
    zuschneiden(dop, ZONE_C, 0.5, os.path.join(AUS, 'ortho_C.jpg'), resampling='average', knoten=False,
                format='JPEG', creationOptions=['QUALITY=90'])
    log('Orthophotos geschrieben')


# ----------------------------------------------------------------------------- Vektor
def zone_geom(zone, puffer=0.0):
    xmin, ymin, xmax, ymax = zone
    ring = ogr.Geometry(ogr.wkbLinearRing)
    for x, y in ((xmin, ymin), (xmax, ymin), (xmax, ymax), (xmin, ymax), (xmin, ymin)):
        ring.AddPoint_2D(x, y)
    poly = ogr.Geometry(ogr.wkbPolygon)
    poly.AddGeometry(ring)
    return poly.Buffer(puffer) if puffer else poly


def alkis_lesen(layer, zone, puffer=20.0):
    gpkg = glob.glob(os.path.join(ROH, 'alkis', '*.gpkg'))[0]
    ds = ogr.Open(gpkg)
    lyr = ds.GetLayerByName(layer)
    xmin, ymin, xmax, ymax = zone
    lyr.SetSpatialFilterRect(xmin - puffer, ymin - puffer, xmax + puffer, ymax + puffer)
    out = []
    for f in lyr:
        g = f.GetGeometryRef()
        if g is None:
            continue
        out.append((dict(f.items()), g.Clone()))
    return out


def osm_lesen(zone, puffer=30.0):
    """OSM-Linien und -Flaechen aus zoneB.osm (Overpass-Abzug), nach UTM32 transformiert."""
    quelle = os.path.join(ROH, 'osm', 'zoneB.osm')
    gdal.SetConfigOption('OSM_USE_CUSTOM_INDEXING', 'NO')
    ds = ogr.Open(quelle)
    wgs = osr.SpatialReference()
    wgs.ImportFromEPSG(4326)
    wgs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    tr = osr.CoordinateTransformation(wgs, UTM)
    gebiet = zone_geom(zone, puffer)
    linien, flaechen, punkte = [], [], []
    for name, ziel in (('lines', linien), ('multipolygons', flaechen), ('points', punkte)):
        lyr = ds.GetLayerByName(name)
        for f in lyr:
            g = f.GetGeometryRef()
            if g is None:
                continue
            g = g.Clone()
            g.Transform(tr)
            if not g.Intersects(gebiet):
                continue
            attrs = dict(f.items())
            tags = {}
            other = attrs.get('other_tags') or ''
            for teil in other.split('","'):
                if '=>' in teil:
                    k, v = teil.split('=>', 1)
                    tags[k.strip('"')] = v.strip('"')
            attrs.update(tags)
            ziel.append((attrs, g))
    log(f'OSM: {len(linien)} Linien, {len(flaechen)} Flaechen, {len(punkte)} Punkte')
    return linien, flaechen, punkte


def vereinigen(geoms):
    acc = ogr.Geometry(ogr.wkbMultiPolygon)
    for g in geoms:
        if g is None or g.IsEmpty():
            continue
        g = g.MakeValid() if not g.IsValid() else g
        if g.GetGeometryType() in (ogr.wkbPolygon, ogr.wkbPolygon25D):
            acc.AddGeometry(g)
        elif g.GetGeometryType() in (ogr.wkbMultiPolygon, ogr.wkbMultiPolygon25D):
            for i in range(g.GetGeometryCount()):
                acc.AddGeometry(g.GetGeometryRef(i))
        elif g.GetGeometryType() == ogr.wkbGeometryCollection:
            for i in range(g.GetGeometryCount()):
                t = g.GetGeometryRef(i)
                if t.GetGeometryType() in (ogr.wkbPolygon, ogr.wkbMultiPolygon):
                    acc.AddGeometry(t)
    return acc.UnionCascaded() if acc.GetGeometryCount() else acc


FAHRBAHN_BREITE = {  # m, falls OSM keine Breite angibt
    'primary': 7.5, 'secondary': 7.0, 'tertiary': 6.5, 'unclassified': 5.5,
    'residential': 5.5, 'living_street': 4.5, 'service': 3.5, 'road': 5.0,
}


def breite(attrs, standard):
    for k in ('width', 'est_width'):
        v = attrs.get(k)
        if v:
            try:
                return float(str(v).replace(',', '.').replace('m', '').strip())
            except ValueError:
                pass
    return standard


def flaechen():
    zone = ZONE_B
    gebiet = zone_geom(zone)
    nutzung = alkis_lesen('nutzung', zone)
    gebaeude = alkis_lesen('gebaeude', zone)
    linien, flaechen_osm, punkte = osm_lesen(zone)

    def alkis(praefixe):
        return vereinigen([g for a, g in nutzung if any(str(a.get('tn', '')).startswith(p) for p in praefixe)])

    strasse = alkis(['42001', '42009'])            # Strassenverkehr, Platz
    weg = alkis(['42006'])                          # Weg
    wald = alkis(['43002', '43003'])               # Wald, Gehoelz
    acker = alkis(['43001 VEG 1010', '43001 VEG 1200'])
    wasser = alkis(['44'])

    # Fahrbahnen: OSM-Achsen mit Breite, auf ALKIS-Strassenflaeche begrenzt
    fahr = []
    hof = []
    fuss = []
    for a, g in linien:
        hw = a.get('highway')
        if not hw:
            continue
        if hw in FAHRBAHN_BREITE and hw != 'service':
            fahr.append(g.Buffer(breite(a, FAHRBAHN_BREITE[hw]) / 2.0, 8))
        elif hw == 'service':
            hof.append(g.Buffer(breite(a, 3.5) / 2.0, 8))
        elif hw in ('footway', 'path', 'cycleway', 'pedestrian', 'steps'):
            fuss.append(g.Buffer(breite(a, 2.0) / 2.0, 8))
    for a, g in flaechen_osm:
        if a.get('amenity') == 'parking' or a.get('highway') in ('pedestrian', 'service'):
            hof.append(g)
        if a.get('landuse') == 'garages':
            hof.append(g)
    fahrbahn = vereinigen(fahr).Intersection(strasse.Buffer(0.5)) if fahr else ogr.Geometry(ogr.wkbMultiPolygon)
    gehweg = strasse.Difference(fahrbahn) if not strasse.IsEmpty() else strasse
    gehweg = vereinigen([gehweg, weg, vereinigen(fuss).Difference(fahrbahn)])
    hofflaeche = vereinigen(hof).Difference(fahrbahn)
    gebaeude_u = vereinigen([g for a, g in gebaeude])
    hofflaeche = hofflaeche.Difference(gebaeude_u)

    # nur Zone B
    ebenen = {
        'fahrbahn': fahrbahn.Intersection(gebiet),
        'gehweg': gehweg.Intersection(gebiet),
        'hof': hofflaeche.Intersection(gebiet),
        'wald': wald.Intersection(gebiet),
        'acker': acker.Intersection(gebiet),
        'wasser': wasser.Intersection(gebiet),
        'gebaeude': gebaeude_u.Intersection(gebiet),
        'strasse': strasse.Intersection(gebiet),
    }
    ziel = os.path.join(AUS, 'flaechen_B.gpkg')
    drv = ogr.GetDriverByName('GPKG')
    if os.path.exists(ziel):
        drv.DeleteDataSource(ziel)
    drv.CreateDataSource(ziel)
    schreibe_flaechen(ebenen)
    ds = ogr.Open(ziel, update=1)
    # OSM-Einzelobjekte fuer spaetere Ausstattung
    lyr = ds.CreateLayer('osm_punkte', UTM, ogr.wkbPoint)
    for feld in ('art', 'wert'):
        lyr.CreateField(ogr.FieldDefn(feld, ogr.OFTString))
    for a, g in punkte:
        for k in ('natural', 'highway', 'amenity', 'barrier', 'emergency'):
            if a.get(k):
                f = ogr.Feature(lyr.GetLayerDefn())
                f.SetField('art', k)
                f.SetField('wert', a[k])
                f.SetGeometry(g)
                lyr.CreateFeature(f)
                break
    lyr = ds.CreateLayer('osm_linien', UTM, ogr.wkbLineString)
    for feld in ('art', 'wert'):
        lyr.CreateField(ogr.FieldDefn(feld, ogr.OFTString))
    for a, g in linien:
        for k in ('barrier', 'highway'):
            if a.get(k):
                f = ogr.Feature(lyr.GetLayerDefn())
                f.SetField('art', k)
                f.SetField('wert', a[k])
                f.SetGeometry(g)
                lyr.CreateFeature(f)
                break
    ds = None
    return ebenen


def schreibe_flaechen(ebenen, nur=None):
    """Schreibt Flaechenebenen als je ein MultiPolygon in flaechen_B.gpkg (ersetzt vorhandene Ebenen)."""
    ds = ogr.Open(os.path.join(AUS, 'flaechen_B.gpkg'), update=1)
    for name, g in ebenen.items():
        if nur and name not in nur:
            continue
        if ds.GetLayerByName(name) is not None:
            ds.DeleteLayer(name)
        lyr = ds.CreateLayer(name, UTM, ogr.wkbMultiPolygon)
        f = ogr.Feature(lyr.GetLayerDefn())
        f.SetGeometry(ogr.ForceToMultiPolygon(g))
        lyr.CreateFeature(f)
        log(f'  {name:13s} {g.GetArea():10.0f} m2')
    ds = None


def gruenflaechen(maske, xmin, ymax, pixel):
    """Rastermaske -> vereinfachte Polygone (ab 3 m2)."""
    h, w = maske.shape
    mem = gdal.GetDriverByName('MEM').Create('', w, h, 1, gdal.GDT_Byte)
    mem.SetGeoTransform((xmin, pixel, 0, ymax, 0, -pixel))
    mem.SetProjection(UTM.ExportToWkt())
    band = mem.GetRasterBand(1)
    band.WriteArray(maske.astype(np.uint8))
    vds = ogr.GetDriverByName('MEM').CreateDataSource('g')
    lyr = vds.CreateLayer('g', UTM, ogr.wkbPolygon)
    lyr.CreateField(ogr.FieldDefn('v', ogr.OFTInteger))
    gdal.Polygonize(band, band, lyr, 0)
    teile = []
    for f in lyr:
        g = f.GetGeometryRef()
        if f.GetField('v') == 1 and g.GetArea() >= 3.0:
            teile.append(g.SimplifyPreserveTopology(0.25).Buffer(0))
    return vereinigen(teile)


def masken(ebenen):
    pixel = 0.2
    xmin, ymin, xmax, ymax = ZONE_B
    n = int(round((xmax - xmin) / pixel))
    mem = gdal.GetDriverByName('MEM').Create('', n, n, 4, gdal.GDT_Byte)
    mem.SetGeoTransform((xmin, pixel, 0, ymax, 0, -pixel))
    mem.SetProjection(UTM.ExportToWkt())
    vds = ogr.GetDriverByName('MEM').CreateDataSource('m')

    def brennen(band, geoms):
        lyr = vds.CreateLayer(f'b{band}_{len(geoms)}_{id(geoms)}', UTM, ogr.wkbMultiPolygon)
        for g in geoms:
            if g is None or g.IsEmpty():
                continue
            f = ogr.Feature(lyr.GetLayerDefn())
            f.SetGeometry(g)
            lyr.CreateFeature(f)
        gdal.RasterizeLayer(mem, [band], lyr, burn_values=[255], options=['ALL_TOUCHED=FALSE'])

    brennen(1, [ebenen['fahrbahn']])
    brennen(2, [ebenen['gehweg'], ebenen['hof']])
    brennen(3, [ebenen['wald'], ebenen['acker']])
    brennen(4, [])  # Kies: vorerst leer, fuer Handarbeit in Zone A
    arr = np.stack([mem.GetRasterBand(i + 1).ReadAsArray() for i in range(4)])
    # ALKIS-Strassenflaeche enthaelt auch Gruenstreifen: im Orthophoto gruene Stellen aus dem Gehweg nehmen
    rgb = gdal.Open(os.path.join(AUS, 'ortho_B.jpg')).ReadAsArray().astype(np.float32)
    rgb = ndimage.uniform_filter(rgb, size=(1, 9, 9))
    exg = (2 * rgb[1] - rgb[0] - rgb[2]) / (rgb.sum(0) + 1)
    gruen = (exg > 0.06) & (arr[1] > 0)
    gruen = ndimage.binary_opening(gruen, iterations=3)
    gruen = ndimage.binary_closing(gruen, iterations=3) & (arr[1] > 0)
    arr[1][gruen] = 0
    gruen_poly = gruenflaechen(gruen, xmin, ymax, pixel)
    ebenen['gruenstreifen'] = gruen_poly
    ebenen['gehweg'] = ebenen['gehweg'].Difference(gruen_poly)
    ebenen['hof'] = ebenen['hof'].Difference(gruen_poly)
    schreibe_flaechen(ebenen, nur=('gehweg', 'hof', 'gruenstreifen'))
    log(f'  Gruenstreifen aus Orthophoto {gruen_poly.GetArea():.0f} m2')
    # Pflaster hat Vorrang vor Erde, Asphalt vor allem
    arr[1][arr[0] > 0] = 0
    arr[2][(arr[0] > 0) | (arr[1] > 0)] = 0
    # weiche Uebergaenge nur auf Erde/Wald, Strassenkanten bleiben scharf
    arr[2] = ndimage.gaussian_filter(arr[2].astype(np.float32), 3).clip(0, 255).astype(np.uint8)
    # Nur RGB schreiben: Unreal fuellt bei PNG-Pixeln mit Alpha 0 die Farbe weiss auf
    # (FillPNGZeroAlpha), ein leerer Kies-Kanal wuerde sonst alle Masken auf 1 setzen.
    out = gdal.GetDriverByName('MEM').Create('', n, n, 3, gdal.GDT_Byte)
    for i in range(3):
        out.GetRasterBand(i + 1).WriteArray(arr[i])
    gdal.GetDriverByName('PNG').CreateCopy(os.path.join(AUS, 'boden_B.png'), out)
    log(f'Bodenmaske {n} x {n} geschrieben')


# ----------------------------------------------------------------------------- Baeume
def baeume():
    dgm = gdal.Open(os.path.join(AUS, 'gelaende_B.tif')).ReadAsArray().astype(np.float32)
    dom = gdal.Open(os.path.join(AUS, 'oberflaeche_B.tif')).ReadAsArray().astype(np.float32)
    ndom = dom - dgm
    # Gebaeude ausblenden (ALKIS + 1,5 m Puffer)
    xmin, ymin, xmax, ymax = ZONE_B
    n = ndom.shape[0]
    mem = gdal.GetDriverByName('MEM').Create('', n, n, 1, gdal.GDT_Byte)
    mem.SetGeoTransform((xmin - 0.5, 1.0, 0, ymax + 0.5, 0, -1.0))
    vds = ogr.GetDriverByName('MEM').CreateDataSource('m')
    lyr = vds.CreateLayer('g', UTM, ogr.wkbPolygon)
    for a, g in alkis_lesen('gebaeude', ZONE_B):
        f = ogr.Feature(lyr.GetLayerDefn())
        f.SetGeometry(g.Buffer(1.5))
        lyr.CreateFeature(f)
    gdal.RasterizeLayer(mem, [1], lyr, burn_values=[1], options=['ALL_TOUCHED=TRUE'])
    geb = mem.ReadAsArray().astype(bool)
    vege = (ndom > 3.0) & ~geb
    glatt = ndimage.gaussian_filter(np.where(vege, ndom, 0), 1.2)
    maxi = ndimage.maximum_filter(glatt, size=7)
    spitzen = (glatt == maxi) & vege & (glatt > 4.0)
    ys, xs = np.nonzero(spitzen)
    ziel = os.path.join(AUS, 'baeume.csv')
    with open(ziel, 'w', newline='', encoding='utf-8') as fh:
        w = csv.writer(fh)
        w.writerow(['x_m', 'y_m', 'boden_m_nhn', 'hoehe_m', 'krone_m'])
        for y, x in zip(ys, xs):
            h = float(ndom[y, x])
            # Kronenradius: Flaeche zusammenhaengender Vegetation ueber halber Baumhoehe im 9-m-Fenster
            fen = vege[max(0, y - 9):y + 10, max(0, x - 9):x + 10] & (ndom[max(0, y - 9):y + 10, max(0, x - 9):x + 10] > h * 0.5)
            r = max(1.5, min(9.0, math.sqrt(fen.sum() / math.pi)))
            e = xmin + x
            nn = ymax - y
            w.writerow([round(e - E0, 2), round(nn - N0, 2), round(float(dgm[y, x]), 2), round(h, 1), round(r, 1)])
    log(f'{len(xs)} Baeume erkannt')


# ----------------------------------------------------------------------------- LoD2
NS = {
    'gml': 'http://www.opengis.net/gml',
    'bldg': 'http://www.opengis.net/citygml/building/1.0',   # LGLN liefert CityGML 1.0
    'core': 'http://www.opengis.net/citygml/1.0',
    'gen': 'http://www.opengis.net/citygml/generics/1.0',
}
FLAECHEN = {'RoofSurface': 'dach', 'WallSurface': 'wand', 'GroundSurface': 'boden',
            'ClosureSurface': 'wand', 'OuterFloorSurface': 'dach', 'OuterCeilingSurface': 'wand'}


def ringe(poly_el):
    out = []
    for teil in ('exterior', 'interior'):
        for r in poly_el.findall(f'gml:{teil}/gml:LinearRing', NS):
            pl = r.find('gml:posList', NS)
            if pl is not None:
                z = [float(v) for v in pl.text.split()]
                pts = [(z[i] - E0, z[i + 1] - N0, z[i + 2]) for i in range(0, len(z) - 2, 3)]
            else:
                pts = []
                for p in r.findall('gml:pos', NS):
                    v = [float(t) for t in p.text.split()]
                    pts.append((v[0] - E0, v[1] - N0, v[2]))
            if len(pts) > 1 and pts[0] == pts[-1]:
                pts = pts[:-1]
            out.append([[round(c, 3) for c in p] for p in pts])
    return out


def lod2():
    
    zb = zone_geom(ZONE_B)
    zc = zone_geom(ZONE_C)
    gebaeude = []
    for datei in sorted(glob.glob(os.path.join(ROH, 'lod2', '*.gml'))):
        baum = ET.parse(datei)
        for b in baum.getroot().iter(f'{{{NS["bldg"]}}}Building'):
            gid = b.get(f'{{{NS["gml"]}}}id')
            flaechen = []
            teile = [b] + b.findall('.//bldg:BuildingPart', NS)
            for t in teile:
                for bb in t.findall('bldg:boundedBy', NS):
                    for art, kurz in FLAECHEN.items():
                        for fl in bb.findall(f'bldg:{art}', NS):
                            for p in fl.iter(f'{{{NS["gml"]}}}Polygon'):
                                r = ringe(p)
                                if r and len(r[0]) >= 3:
                                    flaechen.append({'art': kurz, 'ringe': r})
            if not flaechen:
                continue
            xs = [p[0] for f in flaechen for p in f['ringe'][0]]
            ys = [p[1] for f in flaechen for p in f['ringe'][0]]
            cx, cy = (min(xs) + max(xs)) / 2 + E0, (min(ys) + max(ys)) / 2 + N0
            pt = ogr.Geometry(ogr.wkbPoint)
            pt.AddPoint_2D(cx, cy)
            if not pt.Within(zc):
                continue
            dachform = None
            for s in b.findall('bldg:roofType', NS):
                dachform = s.text
            alkis_id = b.findtext('core:externalReference/core:externalObject/core:name', default='', namespaces=NS)
            ziel = alkis_id in ZIEL_ALKIS
            gebaeude.append({
                'id': gid,
                'alkis': alkis_id,
                'zone': 'B' if pt.Within(zb) else 'C',
                'ziel': ziel,
                'dachform': dachform,
                'flaechen': flaechen,
            })
    with open(os.path.join(AUS, 'gebaeude_lod2.json'), 'w', encoding='utf-8') as fh:
        json.dump(gebaeude, fh, separators=(',', ':'))
    nb = sum(1 for g in gebaeude if g['zone'] == 'B')
    nz = sum(1 for g in gebaeude if g['ziel'])
    log(f'LoD2: {len(gebaeude)} Gebaeude in Zone C, davon {nb} in Zone B, {nz} Zielgebaeude Reherweg 22-26')


def main():
    import sys
    nur = set(sys.argv[1:])  # z. B. "lod2" fuer einen einzelnen Schritt
    if nur:
        if 'lod2' in nur:
            lod2()
        if 'baeume' in nur:
            baeume()
        if 'flaechen' in nur:
            masken(flaechen())
        return
    h0, hmin, hmax = gelaende()
    orthophoto()
    ebenen = flaechen()
    masken(ebenen)
    baeume()
    lod2()
    ursprung = {
        'crs': 'EPSG:25832 (ETRS89 / UTM 32N), Hoehen DHHN2016 m NHN',
        'E0': E0, 'N0': N0, 'H0': round(h0, 2),
        'unreal': 'X = Ost, Y = Sued (-Nord), Z = Hoehe - H0; Einheit cm',
        'zone_A': ZONE_A, 'zone_B': ZONE_B, 'zone_C': ZONE_C,
        'gelaende_C_min_max': [round(hmin, 2), round(hmax, 2)],
        'quellen': ['(c) GeoBasis-DE/LGLN 2026, CC BY 4.0: DGM1, DOM1 (2016), DOP20 (09.03.2025), LoD2 (06/2024), ALKIS',
                    '(c) OpenStreetMap-Mitwirkende, ODbL'],
    }
    with open(os.path.join(AUS, 'ursprung.json'), 'w', encoding='utf-8') as fh:
        json.dump(ursprung, fh, indent=2, ensure_ascii=False)
    log('Fertig:', AUS)


if __name__ == '__main__':
    main()
