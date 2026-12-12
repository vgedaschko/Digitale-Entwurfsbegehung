# Messwerkzeug Einzel-Features: je Blickpunkt Grundzustand (alles an) messen und abbilden,
# dann jedes Feature einzeln aus -> messen, abbilden -> wieder an. Plan in feat_plan.json.
import unreal, json, os, math
# Arbeitsordner (Plan, Flags, Ausgabe) per Umgebungsvariable MESSORDNER, sonst %TEMP%/begehung_messung
SP = os.environ.get('MESSORDNER', os.path.join(os.environ.get('TEMP', '.'), 'begehung_messung')).replace('\\', '/')
TAG = os.environ.get('AUGENTAG', 'f1')
PLAN = json.load(open(SP + '/feat_plan.json'))
OUT = SP + '/feat/' + TAG
os.makedirs(OUT, exist_ok=True)
SR = json.load(open(os.path.join(unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir()), '..', 'Geodaten', 'Aufbereitet', 'meshes', 'strassenraum_reherweg.json')))
A = SR['achse']
def punkt(name, ystart, d, rueck=False, h=1.65, pitch=-4):
    k = min(range(len(A)), key=lambda i: abs(A[i][1] - ystart))
    x, y, nx, ny, zc = A[k]
    tx, ty = -ny, nx
    if rueck: tx, ty = -tx, -ty
    return (name, x + nx * d, y + ny * d, zc + h, -math.degrees(math.atan2(ty, tx)), pitch)
ALLE = {p[0]: p for p in [punkt('fahrbahn_nord', -20, 1.2), punkt('fahrbahn_sued', 60, -1.2, True),
          punkt('gehweg_ost_nord', 0, 6.1), punkt('gehweg_west_nord', 0, -6.2),
          punkt('gehweg_ost_sued', 50, 6.1, True), punkt('bord_nah', 10, 3.6, pitch=-25), punkt('pflaster_nah', 12, 5.2, h=1.3, pitch=-55)]}
PUNKTE = [ALLE[n] for n in PLAN.get('punkte', list(ALLE))]
FEAT = PLAN['features']
SETTLE, MESS = PLAN.get('settle', 120), PLAN.get('mess', 150)
BILDER = PLAN.get('bilder', False)  # nur Bilder, Zeit je Standpunkt eingefroren (Wind gleich)
# Ablauf als Liste von Schritten (punkt, feature-oder-None)
SCHRITTE = []
for p in PUNKTE:
    SCHRITTE.append((p, None))
    for f in FEAT:
        SCHRITTE.append((p, f))
z = {'i': -1, 'phase': 'neu', 'n': 0, 'dts': []}
pc = None
def welt():
    return pc.get_world()
def aktion(a):
    try:
        _aktion(a)
    except Exception as e:
        unreal.log_warning('AKTION FEHLER %s: %s' % (a[:80], e))
def _aktion(a):
    art, _, wert = a.partition(':')
    if art == 'cmd':
        unreal.SystemLibrary.execute_console_command(pc, wert, pc)
    elif art in ('hide', 'show'):
        n = 0
        for act in unreal.GameplayStatics.get_all_actors_with_tag(welt(), unreal.Name('feat_' + wert)):
            act.set_actor_hidden_in_game(art == 'hide')
            n += 1
        unreal.log('FEAT %s %s %d' % (art, wert, n))
    elif art == 'py':
        exec(wert, {'unreal': unreal, 'pc': pc, 'welt': welt, 'komps': komps})
def komps(gruppe, klasse=None):
    k = klasse or unreal.PrimitiveComponent
    r = []
    for act in unreal.GameplayStatics.get_all_actors_with_tag(welt(), unreal.Name('feat_' + gruppe)):
        r += list(act.get_components_by_class(k))
    return r
def tick(dt):
    try:
        _tick(dt)
    except Exception as e:
        unreal.log_warning('TICK FEHLER %s' % e)
        z['phase'] = 'naechster'
def _tick(dt):
    global pc
    if pc is None:
        for p in unreal.ObjectIterator(unreal.PlayerController):
            if p.get_world() is not None:
                pc = p
        return
    if not os.path.exists(SP + '/augen_los.txt') or pc.get_controlled_pawn() is None:
        return
    if z['phase'] == 'neu':
        for c in ['t.MaxFPS 0', 'r.VSync 0', 'PixelStreaming2.WebRTC.Fps 60'] + PLAN.get('init', []):
            aktion(c if ':' in c and c.split(':')[0] in ('cmd', 'hide', 'show', 'py') else 'cmd:' + c)
        z['phase'] = 'naechster'
        return
    if z['phase'] == 'naechster':
        if z['i'] >= 0:
            p, f = SCHRITTE[z['i']]
            if f:
                for a in f['an']:
                    aktion(a)
        z['i'] += 1
        if z['i'] >= len(SCHRITTE):
            open(SP + '/augen_fertig.txt', 'w').write('ok')
            unreal.unregister_slate_post_tick_callback(h)
            return
        p, f = SCHRITTE[z['i']]
        if BILDER and f is None:
            unreal.GameplayStatics.set_game_paused(welt(), False)
        n, x, y, zz, yaw, pitch = p
        pawn = pc.get_controlled_pawn()
        pawn.teleport(unreal.Vector(x * 100, -y * 100, (zz - 1.65 + 1.0) * 100), unreal.Rotator(0, 0, yaw))
        pc.set_control_rotation(unreal.Rotator(0, pitch, yaw))
        if f:
            for a in f['aus']:
                aktion(a)
        z['phase'], z['n'], z['dts'] = 'settle', SETTLE, []
        return
    if z['phase'] == 'settle':
        z['n'] -= 1
        if z['n'] <= 0:
            z['phase'], z['n'] = 'mess', MESS
            if BILDER:
                if SCHRITTE[z['i']][1] is None:
                    unreal.GameplayStatics.set_game_paused(welt(), True)
            else:
                unreal.SystemLibrary.execute_console_command(pc, 'csvprofile start', pc)
        return
    if z['phase'] == 'mess':
        z['dts'].append(dt)
        z['n'] -= 1
        if z['n'] == MESS // 2:
            p, f = SCHRITTE[z['i']]
            if (f is None and PLAN.get('profil_basis')) or (f and f.get('profil')):
                if p[0] in PLAN.get('profil_punkte', [p[0]]):
                    unreal.log('PROFIL %s__%s' % (p[0], f['name'] if f else 'basis'))
                    unreal.SystemLibrary.execute_console_command(pc, 'ProfileGPU', pc)
        if z['n'] <= 0:
            p, f = SCHRITTE[z['i']]
            d = sorted(z['dts'])
            med = d[len(d) // 2] * 1000
            mit = sum(d) / len(d) * 1000
            name = '%s__%s' % (p[0], f['name'] + '_aus' if f else 'basis')
            if not BILDER:
              unreal.SystemLibrary.execute_console_command(pc, 'csvprofile stop', pc)
              open(OUT + '/werte.txt', 'a').write('%s\t%s\t%.2f\t%.2f\n' % (p[0], f['name'] if f else 'basis', med, mit))
            unreal.SystemLibrary.execute_console_command(pc, 'HighResShot 1 filename=' + OUT + '/' + name + '.png', pc)
            unreal.log('SCHRITT ' + name)
            z['phase'], z['n'] = 'shot', 60
        return
    if z['phase'] == 'shot':
        z['n'] -= 1
        if z['n'] <= 0:
            z['phase'] = 'naechster'
h = unreal.register_slate_post_tick_callback(tick)
