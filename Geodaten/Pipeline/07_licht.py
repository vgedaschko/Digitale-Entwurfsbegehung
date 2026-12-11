"""Schritt 7: Licht, Himmel, Dunst und Bildeinstellungen der Hameln-Karte auf physikalische Werte bringen.

Grundlage: Recherche "Licht, Himmel, Nebel und Wetter" (Epic-Doku 5.8). Demo-Zeit 21. September, 17:00 MESZ,
Sonne 21 Grad hoch aus 242 Grad (WSW). Wiederholbar; aendert nur die Licht-Actors im Ordner "Licht".
Aufruf:  UnrealEditor-Cmd.exe Entwurfsbegehung.uproject -run=pythonscript -script=.../07_licht.py
"""
import math

import unreal

KARTE = '/Game/Hameln/Begehung_Reherweg'
SONNE_HOEHE, SONNE_AZIMUT = 21.0, 242.0   # Grad; Azimut von Nord im Uhrzeigersinn


def log(*a):
    unreal.log('[Hameln] ' + ' '.join(str(x) for x in a))


def setze(obj, werte):
    for k, v in werte:
        try:
            obj.set_editor_property(k, v)
        except Exception as e:
            log('nicht gesetzt', type(obj).__name__, k, e)


def main():
    les = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
    les.load_level(KARTE)
    eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    akt = eas.get_all_level_actors()

    # Lichtrichtung = von der Sonne weg. Unreal: X Ost, Y Sued; Yaw dreht X nach Y.
    richt = math.radians(SONNE_AZIMUT + 180)
    ost, nord = math.sin(richt), math.cos(richt)
    yaw = math.degrees(math.atan2(-nord, ost))
    for a in akt:
        if a.get_actor_label() == 'Sonnenstand_Hameln':
            eas.destroy_actor(a)   # fester Demo-Sonnenstand, Regler kommt spaeter
    for a in eas.get_all_level_actors():
        if isinstance(a, unreal.DirectionalLight):
            a.set_actor_rotation(unreal.Rotator(0, -SONNE_HOEHE, yaw), False)
            c = a.get_component_by_class(unreal.DirectionalLightComponent)
            setze(c, (('intensity', 120000.0), ('light_source_angle', 0.545), ('atmosphere_sun_light', True),
                      ('cast_cloud_shadows', True), ('light_color', unreal.Color(255, 255, 255, 255))))
            log('Sonne yaw', round(yaw, 1), 'pitch', -SONNE_HOEHE)
        elif isinstance(a, unreal.SkyLight):
            c = a.get_component_by_class(unreal.SkyLightComponent)
            setze(c, (('real_time_capture', True), ('intensity', 1.0)))
        elif isinstance(a, unreal.SkyAtmosphere):
            c = a.get_component_by_class(unreal.SkyAtmosphereComponent)
            setze(c, (('aerial_pespective_view_distance_scale', 2.0), ('multi_scattering_factor', 1.0),
                      ('mie_anisotropy', 0.8)))
        elif isinstance(a, unreal.ExponentialHeightFog):
            c = a.get_component_by_class(unreal.ExponentialHeightFogComponent)
            setze(c, (('fog_density', 0.008), ('fog_height_falloff', 0.2), ('start_distance', 4000.0),
                      ('fog_max_opacity', 1.0), ('enable_volumetric_fog', False),
                      ('fog_inscattering_luminance', unreal.LinearColor(0, 0, 0, 1)),
                      ('directional_inscattering_luminance', unreal.LinearColor(0, 0, 0, 1))))
        elif isinstance(a, unreal.PostProcessVolume) and a.get_actor_label() == 'Bildeinstellungen':
            s = a.get_editor_property('settings')
            werte = (
                ('auto_exposure_method', unreal.AutoExposureMethod.AEM_HISTOGRAM),
                ('auto_exposure_min_brightness', 8.0), ('auto_exposure_max_brightness', 15.0),
                ('auto_exposure_bias', 0.0), ('auto_exposure_speed_up', 3.0), ('auto_exposure_speed_down', 1.5),
                ('local_exposure_highlight_contrast_scale', 0.8), ('local_exposure_shadow_contrast_scale', 0.9),
                ('local_exposure_detail_strength', 1.0), ('local_exposure_blurred_luminance_blend', 0.6),
                ('bloom_intensity', 0.4), ('vignette_intensity', 0.2), ('film_grain_intensity', 0.0),
                ('motion_blur_amount', 0.0), ('scene_fringe_intensity', 0.0), ('lens_flare_intensity', 0.0),
                ('depth_of_field_focal_distance', 0.0),
            )
            for k, v in werte:
                try:
                    s.set_editor_property('override_' + k, True)
                except Exception:
                    pass
            setze(s, werte)
            a.set_editor_property('settings', s)
    les.save_current_level()
    log('Licht fertig')


main()
