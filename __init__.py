"""
Dynamic Sun — Add-on Blender 5.1.2
====================================
Lumiere solaire physiquement realiste, calculee depuis l'heure, la date
et la position geographique. Compatible avec tous les modeles de ciel
disponibles (Hosek-Wilkie, Nishita, Preetham...), detecte automatiquement.
"""

bl_info = {
    "name": "Dynamic Sun",
    "author": "Mikael",
    "version": (1, 0, 0),
    "blender": (5, 1, 0),
    "location": "Properties > World > Dynamic Sun",
    "description": "Lumiere solaire realiste calculee selon l'heure, la date et la localisation geographique",
    "category": "Lighting",
    "doc_url": "",
    "tracker_url": "",
}

import bpy
import math
from mathutils import Vector


# ──────────────────────────────────────────────────────────────
#  Detection du bon enum sky_type pour la version de Blender
# ──────────────────────────────────────────────────────────────

SKY_ENUM = None
SKY_ENUM_ALL = []


def detect_sky_enum():
    """
    Retourne le meilleur enum sky_type disponible dans cette version de Blender.
    Priorite : HOSEK_WILKIE > NISHITA > PREETHAM > MULTIPLE_SCATTERING > SINGLE_SCATTERING

    Lit l'enum directement sur la classe (bpy.types), sans creer de donnee.
    Cela fonctionne meme dans un contexte restreint (ex: pendant register()).
    """
    prop = bpy.types.ShaderNodeTexSky.bl_rna.properties.get("sky_type")
    available = [item.identifier for item in prop.enum_items]

    for candidate in ("HOSEK_WILKIE", "NISHITA", "PREETHAM",
                       "MULTIPLE_SCATTERING", "SINGLE_SCATTERING"):
        if candidate in available:
            return candidate, available
    return available[0], available


# ──────────────────────────────────────────────────────────────
#  Calcul de la position solaire (algorithme NOAA simplifie)
# ──────────────────────────────────────────────────────────────

def solar_position(hour: float, day: int, lat_deg: float, lon_deg: float):
    """Retourne (azimuth_rad, elevation_rad) du soleil."""
    lat = math.radians(lat_deg)

    declination = math.radians(23.45 * math.sin(math.radians(360 / 365 * (day - 81))))

    B = math.radians(360 / 365 * (day - 81))
    eot = 9.87 * math.sin(2 * B) - 7.53 * math.cos(B) - 1.5 * math.sin(B)

    time_correction = eot / 60 + lon_deg / 15
    solar_time = hour + time_correction
    hour_angle = math.radians(15 * (solar_time - 12))

    sin_elev = (math.sin(lat) * math.sin(declination)
                + math.cos(lat) * math.cos(declination) * math.cos(hour_angle))
    sin_elev = max(-1.0, min(1.0, sin_elev))
    elevation = math.asin(sin_elev)

    cos_az_num = (math.sin(declination) - math.sin(elevation) * math.sin(lat))
    cos_az_den = math.cos(elevation) * math.cos(lat)
    if abs(cos_az_den) < 1e-9:
        azimuth = 0.0
    else:
        cos_az = max(-1.0, min(1.0, cos_az_num / cos_az_den))
        azimuth = math.acos(cos_az)
        if math.sin(hour_angle) > 0:
            azimuth = 2 * math.pi - azimuth

    return azimuth, elevation


def elevation_to_sun_direction(azimuth: float, elevation: float) -> Vector:
    """Convertit azimut/elevation en vecteur de direction Blender (Z=up)."""
    x = -math.sin(azimuth) * math.cos(elevation)
    y = -math.cos(azimuth) * math.cos(elevation)
    z = math.sin(elevation)
    return Vector((x, y, z)).normalized()


# ──────────────────────────────────────────────────────────────
#  Intensite solaire physique (modele simplifie Bird)
# ──────────────────────────────────────────────────────────────

def sun_strength_from_elevation(elevation_rad: float, turbidity: float, base_strength: float) -> float:
    """Calcule l'irradiance normalisee pour Blender (0-10)."""
    elev_deg = math.degrees(elevation_rad)
    if elev_deg <= 0:
        return 0.0

    denom = (math.sin(elevation_rad)
             + 0.50572 * pow(max(elev_deg + 6.07995, 0.0001), -1.6364))
    air_mass = 1.0 / max(denom, 0.001)
    air_mass = min(air_mass, 40.0)

    rayleigh = math.exp(-0.1 * air_mass)
    aerosol = math.exp(-0.05 * turbidity * air_mass)
    transmittance = rayleigh * aerosol

    return max((transmittance * 10.0) * base_strength, 0.0)


# ──────────────────────────────────────────────────────────────
#  Application des parametres sur le noeud Sky (adaptatif)
# ──────────────────────────────────────────────────────────────

def apply_sky_params(sky_node, scene, elevation_rad: float, azimuth_rad: float):
    """Parametre le noeud Sky Texture selon le modele disponible."""
    direction = elevation_to_sun_direction(azimuth_rad, elevation_rad)
    s = scene.dynamic_sun

    if SKY_ENUM in ("HOSEK_WILKIE", "PREETHAM"):
        if hasattr(sky_node, "sun_direction"):
            sky_node.sun_direction = direction
        if hasattr(sky_node, "turbidity"):
            sky_node.turbidity = s.turbidity
        if hasattr(sky_node, "ground_albedo"):
            sky_node.ground_albedo = s.ground_albedo

    elif SKY_ENUM == "NISHITA":
        if hasattr(sky_node, "sun_direction"):
            sky_node.sun_direction = direction
        if hasattr(sky_node, "sun_disc"):
            sky_node.sun_disc = True
        if hasattr(sky_node, "sun_size"):
            sky_node.sun_size = math.radians(s.sun_size)
        if hasattr(sky_node, "altitude"):
            sky_node.altitude = s.altitude
        if hasattr(sky_node, "dust_density"):
            sky_node.dust_density = min(s.turbidity / 10.0, 1.0)
        if hasattr(sky_node, "air_density"):
            sky_node.air_density = 1.0

    else:
        if hasattr(sky_node, "sun_direction"):
            sky_node.sun_direction = direction

    strength = sun_strength_from_elevation(elevation_rad, s.turbidity, s.strength)
    bg_node = scene.world.node_tree.nodes.get("DynSun_Background")
    if bg_node:
        bg_node.inputs["Strength"].default_value = max(strength, 0.0)


# ──────────────────────────────────────────────────────────────
#  Construction / mise a jour des noeuds World
# ──────────────────────────────────────────────────────────────

def setup_world_sky(scene):
    """Configure les noeuds World avec le meilleur ciel disponible."""
    world = scene.world
    if world is None:
        world = bpy.data.worlds.new("DynamicSun_World")
        scene.world = world

    world.use_nodes = True
    ntree = world.node_tree
    nodes = ntree.nodes
    links = ntree.links

    for n in list(nodes):
        if n.name.startswith("DynSun_"):
            nodes.remove(n)

    bg_node = nodes.get("Background") or nodes.new("ShaderNodeBackground")
    bg_node.name = "DynSun_Background"
    bg_node.location = (300, 300)

    out_node = nodes.get("World Output") or nodes.new("ShaderNodeOutputWorld")
    out_node.location = (600, 300)

    sky_node = nodes.new("ShaderNodeTexSky")
    sky_node.name = "DynSun_SkyTexture"
    sky_node.location = (-200, 300)

    try:
        sky_node.sky_type = SKY_ENUM
    except TypeError as e:
        prop = sky_node.bl_rna.properties.get("sky_type")
        if prop:
            sky_node.sky_type = prop.enum_items[0].identifier
        print(f"[DynamicSun] Avertissement sky_type : {e}")

    coord_node = nodes.new("ShaderNodeTexCoord")
    coord_node.name = "DynSun_TexCoord"
    coord_node.location = (-500, 300)

    if scene.dynamic_sun.add_haze:
        haze_node = nodes.new("ShaderNodeBackground")
        haze_node.name = "DynSun_HazeBg"
        haze_node.location = (300, 100)
        haze_node.inputs["Color"].default_value = (0.95, 0.90, 0.80, 1.0)
        haze_node.inputs["Strength"].default_value = 0.15

        grad_node = nodes.new("ShaderNodeTexGradient")
        grad_node.name = "DynSun_HazeGrad"
        grad_node.location = (0, 50)
        grad_node.gradient_type = 'LINEAR'

        mapping_node = nodes.new("ShaderNodeMapping")
        mapping_node.name = "DynSun_HazeMapping"
        mapping_node.location = (-200, 50)
        mapping_node.inputs["Rotation"].default_value = (math.radians(-90), 0, 0)
        mapping_node.inputs["Scale"].default_value = (1, 6, 1)

        mix_node = nodes.new("ShaderNodeMixShader")
        mix_node.name = "DynSun_HazeMix"
        mix_node.location = (480, 200)

        links.new(coord_node.outputs["Generated"], mapping_node.inputs["Vector"])
        links.new(mapping_node.outputs["Vector"], grad_node.inputs["Vector"])
        links.new(grad_node.outputs["Fac"], mix_node.inputs["Fac"])
        links.new(bg_node.outputs["Background"], mix_node.inputs[1])
        links.new(haze_node.outputs["Background"], mix_node.inputs[2])
        links.new(mix_node.outputs["Shader"], out_node.inputs["Surface"])
    else:
        for link in list(out_node.inputs["Surface"].links):
            links.remove(link)
        links.new(bg_node.outputs["Background"], out_node.inputs["Surface"])

    links.new(coord_node.outputs["Generated"], sky_node.inputs["Vector"])
    links.new(sky_node.outputs["Color"], bg_node.inputs["Color"])

    return sky_node


# ──────────────────────────────────────────────────────────────
#  Lampe Sun physique
# ──────────────────────────────────────────────────────────────

SUN_OBJ_NAME = "DynamicSun_Light"


def get_or_create_sun(scene):
    """Recupere ou cree l'objet lampe Soleil."""
    sun_obj = bpy.data.objects.get(SUN_OBJ_NAME)
    if sun_obj is None or sun_obj.type != 'LIGHT' or sun_obj.data.type != 'SUN':
        if sun_obj is not None:
            bpy.data.objects.remove(sun_obj, do_unlink=True)
        light_data = bpy.data.lights.new(name=SUN_OBJ_NAME, type='SUN')
        sun_obj = bpy.data.objects.new(SUN_OBJ_NAME, light_data)
        scene.collection.objects.link(sun_obj)
    return sun_obj


def direction_to_euler(direction: Vector):
    """Calcule la rotation Euler XYZ pour qu'une lampe Sun pointe vers `direction`."""
    z_neg = -direction
    up = Vector((0, 0, 1))
    if abs(z_neg.dot(up)) > 0.9999:
        up = Vector((1, 0, 0))

    x_axis = up.cross(z_neg).normalized()
    y_axis = z_neg.cross(x_axis).normalized()

    import mathutils
    rot_mat = mathutils.Matrix((
        (x_axis.x, y_axis.x, z_neg.x),
        (x_axis.y, y_axis.y, z_neg.y),
        (x_axis.z, y_axis.z, z_neg.z),
    ))
    return rot_mat.to_euler('XYZ')


# ──────────────────────────────────────────────────────────────
#  Callback principal
# ──────────────────────────────────────────────────────────────

def update_sun(self, context):
    scene = context.scene
    s = scene.dynamic_sun

    az, el = solar_position(s.hour, s.day, s.latitude, s.longitude)

    if scene.render.engine != 'CYCLES':
        scene.render.engine = 'CYCLES'

    sky_node = setup_world_sky(scene)
    apply_sky_params(sky_node, scene, el, az)

    sun_obj = get_or_create_sun(scene)
    direction = elevation_to_sun_direction(az, el)

    if el > math.radians(-5):
        sun_obj.hide_viewport = False
        sun_obj.hide_render = False
        sun_obj.rotation_euler = direction_to_euler(direction)

        light = sun_obj.data
        light.energy = sun_strength_from_elevation(el, s.turbidity, s.strength)
        light.angle = math.radians(s.sun_size)
        light.use_shadow = True

        el_deg = math.degrees(el)
        if el_deg < 5:
            t = max(0.0, el_deg / 5.0)
            light.color = (1.0, 0.5 + 0.5 * t, 0.2 + 0.8 * t)
        elif el_deg < 20:
            t = (el_deg - 5) / 15.0
            light.color = (1.0, 0.9 + 0.1 * t, 0.8 + 0.2 * t)
        else:
            light.color = (1.0, 1.0, 1.0)
    else:
        sun_obj.hide_viewport = True
        sun_obj.hide_render = True


# ──────────────────────────────────────────────────────────────
#  PropertyGroup — stocke tous les reglages de l'add-on
# ──────────────────────────────────────────────────────────────

class DynamicSunSettings(bpy.types.PropertyGroup):
    hour: bpy.props.FloatProperty(
        name="Heure",
        description="Heure solaire (0 = minuit, 12 = midi)",
        default=12.0, min=0.0, max=24.0, step=10,
        update=update_sun
    )
    day: bpy.props.IntProperty(
        name="Jour de l'annee",
        description="Jour julien (1-365)",
        default=172, min=1, max=365,
        update=update_sun
    )
    latitude: bpy.props.FloatProperty(
        name="Latitude (deg)",
        description="Latitude geographique en degres",
        default=46.0, min=-90.0, max=90.0,
        update=update_sun
    )
    longitude: bpy.props.FloatProperty(
        name="Longitude (deg)",
        description="Longitude geographique en degres",
        default=2.0, min=-180.0, max=180.0,
        update=update_sun
    )
    turbidity: bpy.props.FloatProperty(
        name="Turbidite",
        description="Clarte de l'atmosphere (2=clair, 10=brumeux)",
        default=2.5, min=1.0, max=10.0, step=5,
        update=update_sun
    )
    strength: bpy.props.FloatProperty(
        name="Intensite solaire",
        description="Multiplicateur d'intensite du soleil",
        default=1.0, min=0.0, max=5.0, step=10,
        update=update_sun
    )
    ground_albedo: bpy.props.FloatProperty(
        name="Albedo du sol",
        description="Reflectivite du sol (0=sombre, 1=neige)",
        default=0.3, min=0.0, max=1.0,
        update=update_sun
    )
    altitude: bpy.props.FloatProperty(
        name="Altitude (m)",
        description="Altitude de la camera/scene en metres",
        default=0.0, min=0.0, max=60000.0, step=100,
        update=update_sun
    )
    sun_size: bpy.props.FloatProperty(
        name="Taille du disque solaire (deg)",
        description="Diametre angulaire du soleil",
        default=0.545, min=0.01, max=5.0, step=1,
        update=update_sun
    )
    add_haze: bpy.props.BoolProperty(
        name="Brume horizon",
        description="Ajouter une couche de brume a l'horizon",
        default=False,
        update=update_sun
    )


# ──────────────────────────────────────────────────────────────
#  Panneau UI
# ──────────────────────────────────────────────────────────────

class WORLD_PT_DynamicSun(bpy.types.Panel):
    bl_label = "Dynamic Sun"
    bl_idname = "WORLD_PT_dynamic_sun"
    bl_space_type = 'PROPERTIES'
    bl_region_type = 'WINDOW'
    bl_context = "world"

    def draw(self, context):
        layout = self.layout
        s = context.scene.dynamic_sun

        box = layout.box()
        box.label(text=f"Modele ciel : {SKY_ENUM}", icon='INFO')

        box = layout.box()
        box.label(text="Temps", icon='TIME')
        box.prop(s, "hour", slider=True)
        box.prop(s, "day", slider=True)

        box = layout.box()
        box.label(text="Localisation", icon='WORLD')
        row = box.row(align=True)
        row.prop(s, "latitude")
        row.prop(s, "longitude")
        box.prop(s, "altitude")

        box = layout.box()
        box.label(text="Atmosphere", icon='MOD_FLUID')
        box.prop(s, "turbidity", slider=True)
        box.prop(s, "ground_albedo", slider=True)
        box.prop(s, "add_haze")

        box = layout.box()
        box.label(text="Soleil", icon='LIGHT_SUN')
        box.prop(s, "strength", slider=True)
        box.prop(s, "sun_size", slider=True)

        az, el = solar_position(s.hour, s.day, s.latitude, s.longitude)
        el_deg = math.degrees(el)
        az_deg = math.degrees(az)
        phase = ("Nuit" if el_deg < -6 else
                 "Crepuscule" if el_deg < 0 else
                 "Lever/Coucher" if el_deg < 10 else "Jour")

        box = layout.box()
        box.label(text="Position calculee", icon='ORIENTATION_GLOBAL')
        col = box.column(align=True)
        col.label(text=f"  Elevation : {el_deg:+.1f} deg")
        col.label(text=f"  Azimut    : {az_deg % 360:.1f} deg")
        col.label(text=f"  Phase     : {phase}")

        layout.separator()
        layout.operator("world.dynamic_sun_apply", text="Appliquer", icon='CHECKMARK')


class WORLD_OT_DynamicSunApply(bpy.types.Operator):
    bl_idname = "world.dynamic_sun_apply"
    bl_label = "Appliquer Dynamic Sun"
    bl_description = "Genere ou met a jour la lumiere solaire realiste"

    def execute(self, context):
        update_sun(None, context)
        self.report({'INFO'}, f"Dynamic Sun applique (modele : {SKY_ENUM})")
        return {'FINISHED'}


# ──────────────────────────────────────────────────────────────
#  Enregistrement de l'add-on
# ──────────────────────────────────────────────────────────────

CLASSES = (
    DynamicSunSettings,
    WORLD_PT_DynamicSun,
    WORLD_OT_DynamicSunApply,
)


def register():
    global SKY_ENUM, SKY_ENUM_ALL
    SKY_ENUM, SKY_ENUM_ALL = detect_sky_enum()

    for cls in CLASSES:
        bpy.utils.register_class(cls)

    bpy.types.Scene.dynamic_sun = bpy.props.PointerProperty(type=DynamicSunSettings)


def unregister():
    del bpy.types.Scene.dynamic_sun

    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()
