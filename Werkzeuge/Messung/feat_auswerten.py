# Auswertung: je Blickpunkt und Feature Kosten (ms) und Bildwirkung (Anteil sichtbar veraenderter Pixel)
import os, sys, glob
import numpy as np
from PIL import Image, ImageDraw, ImageFont
D = sys.argv[1]
W = {}
for z in open(os.path.join(D, 'werte.txt')):
    p, f, med, mit = z.split('\t')
    W[(p, f)] = (float(med), float(mit))
try:
    font = ImageFont.truetype('C:/Windows/Fonts/arial.ttf', 26)
except Exception:
    font = None
def lade(n):
    f = os.path.join(D, n + '.png')
    return np.asarray(Image.open(f).convert('RGB')).astype(np.int16) if os.path.exists(f) else None
punkte = sorted({p for p, f in W})
feats = [f for f in dict.fromkeys(f for p, f in W) if f != 'basis']
os.makedirs(os.path.join(D, 'vergleich'), exist_ok=True)
zeilen = []
for f in feats:
    kosten, wirkung = [], []
    for p in punkte:
        if (p, f) not in W:
            continue
        kosten.append(W[(p, 'basis')][0] - W[(p, f)][0])
        a, b = lade(p + '__basis'), lade(p + '__' + f + '_aus')
        if a is None or b is None:
            wirkung.append(float('nan')); continue
        d = np.abs(a - b).max(axis=2)
        wirkung.append(100.0 * (d > 12).mean())
        # Bild: Basis | ohne Feature | Unterschied
        h = (np.clip(d * 4, 0, 255)).astype(np.uint8)
        ha = np.stack([h, h // 3, h // 3], 2)
        k = lambda x: Image.fromarray(x.astype(np.uint8)).resize((960, 540))
        im = Image.new('RGB', (2900, 600), 'white')
        for i, (t, x) in enumerate((('mit ' + f, k(a)), ('ohne ' + f, k(b)), ('Unterschied (hell = sichtbar)', Image.fromarray(ha).resize((960, 540))))):
            im.paste(x, (i * 970, 50)); ImageDraw.Draw(im).text((i * 970 + 5, 10), t, fill='black', font=font)
        im.save(os.path.join(D, 'vergleich', f'{f}__{p}.jpg'), quality=85)
    zeilen.append((f, kosten, wirkung))
print('Feature\tKosten ms je Punkt (mit minus ohne)\tsichtbar veraenderte Pixel %')
for f, k, w in zeilen:
    print('%-24s %s | mittel %.2f ms | %s' % (f, ' '.join('%5.2f' % x for x in k), sum(k) / len(k), ' '.join('%5.1f' % x for x in w)))
print('Punkte:', punkte)
print('Basis ms:', ' '.join('%s %.2f' % (p, W[(p, 'basis')][0]) for p in punkte))
