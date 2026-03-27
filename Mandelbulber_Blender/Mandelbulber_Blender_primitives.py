"""
HT_ML Mandelbulber Primitive Exporter
Blender Addon v1.0

Author: HT_ML_TOOLS (zookosski) + Claude (Anthropic)
Blender: 3.6+
Description: Export Blender primitives as Mandelbulber 2.34 .fract settings.
             Place/rotate/scale objects in Blender's viewport, then export
             directly to clipboard or .fract file for use in Mandelbulber.

Install: Edit > Preferences > Add-ons > Install > select this .py file > Enable
Panel:   Properties > Object (N-Panel sidebar) > MDB Primitive tab
         Properties > Scene (N-Panel sidebar) > MDB Scene tab

Workflow:
  1. Add primitives (Shift+A) — Mesh > UV Sphere / Cube / Cylinder etc.
  2. Select object, go to N-panel > MDB Primitive tab
  3. Set primitive type and MDB-specific settings
  4. Go to MDB Scene tab, configure scene settings
  5. Click 'Copy .FRACT to Clipboard'
  6. In Mandelbulber: File > Load settings from clipboard

PHASE 2 (planned): Blender material → MDB material translation
"""

bl_info = {
    "name":        "MDB Primitive Exporter",
    "author":      "HT_ML_TOOLS + Claude (Anthropic)",
    "version":     (1, 0, 0),
    "blender":     (3, 6, 0),
    "location":    "View3D > N-Panel > MDB",
    "description": "Export Blender primitives as Mandelbulber 2.34 .fract settings",
    "category":    "Import-Export",
    "doc_url":     "https://github.com/zookosski/HT_ML_TOOLS-",
}

import bpy
import math
import os
from bpy.props import (
    EnumProperty, FloatProperty, IntProperty,
    BoolProperty, FloatVectorProperty, StringProperty
)
from bpy.types import PropertyGroup, Panel, Operator


# ══════════════════════════════════════════════════════════════════
# CONSTANTS
# ══════════════════════════════════════════════════════════════════

VERSION = "2.34"

# Primitive types — maps to Mandelbulber primitive_TYPE_N_* params
PRIM_TYPES = [
    ('sphere',    'Sphere',       'Sphere — radius from uniform scale'),
    ('box',       'Box',          'Box — size from scale (default cube is 2×2×2)'),
    ('cylinder',  'Cylinder',     'Cylinder — radius & height from scale'),
    ('cone',      'Cone',         'Cone — radius & height from scale'),
    ('torus',     'Torus',        'Torus — ring radius & tube size from scale + wall thickness'),
    ('circle',    'Circle',       'Circle/Disk — radius from scale'),
    ('rectangle', 'Rectangle',    '⭐ Use for Blender Plane — finite width×height quad'),
    ('plane',     'Plane (∞)',    'Infinite plane — wall thickness only. NOT for Blender Plane mesh — use Rectangle instead'),
    ('ellipsoid', 'Ellipsoid',    'Ellipsoid — uses all 3 scale axes as size x y z'),
    ('prism',     'Prism',        'Triangular prism — apex angle, triangle height, extrusion length'),
    ('water',     'Water',        'Water/wave plane — length & amplitude'),
    ('none',      'None (skip)',  'Not a MDB primitive — will be skipped on export'),
]

# Boolean operators — confirmed from v2.34 .fract files
BOOL_OPS = [
    ('0', 'OR (Union)',         'Default — union with other primitives'),
    ('1', 'AND (Intersection)', 'Keep only overlapping volume'),
    ('2', 'SUB (Complement)',   'Subtract from scene'),
    ('3', 'rev SUB (B-A)',      'Reverse subtraction'),
]

# Helpers
def f6(n):
    """Format float to 6 decimal places, strip trailing zeros"""
    return f"{float(n):.6f}".rstrip('0').rstrip('.')

def deg(rad):
    """Radians to degrees, formatted"""
    return f6(math.degrees(rad))


# ══════════════════════════════════════════════════════════════════
# PROPERTY GROUPS
# ══════════════════════════════════════════════════════════════════

class MDB_PrimitiveProps(PropertyGroup):
    """Per-object MDB primitive settings — stored in obj.mdb"""

    prim_type: EnumProperty(
        name="Primitive Type",
        description="Which Mandelbulber primitive this object represents",
        items=PRIM_TYPES,
        default='none'
    )

    # ── Core flags ──
    enabled: BoolProperty(
        name="Enabled",
        description="primitive_TYPE_N_enabled",
        default=True
    )
    empty: BoolProperty(
        name="Empty (hollow)",
        description="primitive_TYPE_N_empty — hollow shell",
        default=False
    )
    material_id: IntProperty(
        name="Material ID",
        description="primitive_TYPE_N_material_id — which MDB material slot (1–9)",
        default=1, min=1, max=9
    )
    calc_order: IntProperty(
        name="Calculation Order",
        description="primitive_TYPE_N_calculation_order",
        default=1, min=1, max=20
    )
    bool_op: EnumProperty(
        name="Boolean Operator",
        description="primitive_TYPE_N_boolean_operator",
        items=BOOL_OPS,
        default='0'
    )

    # ── Smooth DE Combine ──
    sdf_enable: BoolProperty(
        name="Smooth DE Combine",
        description="primitive_TYPE_N_smooth_de_combine_enable",
        default=False
    )
    sdf_distance: FloatProperty(
        name="Smooth Distance",
        description="primitive_TYPE_N_smooth_de_combine_distance — blend radius (k factor)",
        default=1.0, min=0.001, max=10.0, step=0.01
    )

    # ── Wall thickness (used by all types; torus = tube radius) ──
    wall_thickness: FloatProperty(
        name="Wall Thickness",
        description="primitive_TYPE_N_wall_thickness\n"
                    "For torus: this IS the tube radius\n"
                    "For others: shell thickness when Empty is enabled",
        default=0.05, min=0.0, max=10.0, step=0.01
    )

    # ── Repeat ──
    repeat: FloatVectorProperty(
        name="Repeat",
        description="primitive_TYPE_N_repeat x y z — tiling/repetition vector (0 = no repeat)",
        default=(0.0, 0.0, 0.0), size=3
    )

    # ── Prism-specific (Mandelbulber uses these instead of width/height) ──
    prism_angle: FloatProperty(
        name="Prism Apex Angle °",
        description="primitive_prism_N_prism_angle — apex angle of triangle cross-section",
        default=60.0, min=1.0, max=178.0, step=1.0
    )
    trangle_height: FloatProperty(
        name="Triangle Height",
        description="primitive_prism_N_trangle_height — height of triangle face\n"
                    "(Note: 'trangle' is an intentional Mandelbulber source typo)",
        default=1.0, min=0.001, max=100.0, step=0.1
    )

    # ── Water-specific ──
    water_length: FloatProperty(
        name="Wave Length",
        description="primitive_water_N_length",
        default=0.5, min=0.001, max=10.0, step=0.01
    )
    water_amplitude: FloatProperty(
        name="Relative Amplitude",
        description="primitive_water_N_relative_amplitude",
        default=0.2, min=0.0, max=5.0, step=0.01
    )
    water_iterations: IntProperty(
        name="Iterations",
        description="primitive_water_N_iterations — wave detail passes",
        default=4, min=1, max=16
    )
    water_anim_speed: FloatProperty(
        name="Anim Speed",
        description="primitive_water_N_anim_speed",
        default=1.0, min=0.0, max=10.0, step=0.01
    )
    water_anim_prog: FloatProperty(
        name="Anim Progression Speed",
        description="primitive_water_N_anim_progression_speed",
        default=1.0, min=0.0, max=10.0, step=0.01
    )


class MDB_SceneProps(PropertyGroup):
    """Scene-level MDB export settings — stored in scene.mdb"""

    # ── Render quality ──
    de_factor: FloatProperty(
        name="DE Factor",
        description="DE_factor — ray march step multiplier (0.1–1.0, lower = safer/slower)",
        default=0.5, min=0.1, max=1.0, step=0.05
    )
    detail_level: FloatProperty(
        name="Detail Level",
        description="detail_level — render quality multiplier",
        default=2.0, min=0.1, max=8.0, step=0.1
    )

    # ── Limits (bounding box) ──
    limits_enabled: BoolProperty(
        name="Enable Limits (Bounding Box)",
        description="limits_enabled — confine rendering to a cube",
        default=True
    )
    limit_size: FloatProperty(
        name="Limit Size",
        description="limit_max / limit_min — cube half-size (3.486784401 = MDB default)",
        default=3.486784401, min=0.1, max=100.0, step=0.1
    )

    # ── Scene flags ──
    ambient_occlusion: BoolProperty(
        name="Ambient Occlusion",
        description="ambient_occlusion_enabled",
        default=True
    )
    raytraced_reflections: BoolProperty(
        name="Raytraced Reflections",
        description="raytraced_reflections",
        default=True
    )

    # ── Formula (fractal formula — 0 = none/primitives only) ──
    formula_1: IntProperty(
        name="Formula 1",
        description="formula_1 — fractal formula index (0 = none, primitives only)",
        default=0, min=0, max=9999
    )

    view_distance_max: FloatProperty(
        name="Max View Distance",
        description="view_distance_max — how far MDB looks for surfaces (increase if scene appears grey/empty)",
        default=50.0, min=1.0, max=10000.0, step=1.0
    )
    override_view_distance: BoolProperty(
        name="Override View Distance",
        description="Manually set view_distance_max instead of deriving from camera clip_end",
        default=False
    )

    # ── All-primitives global transform ──
    use_all_primitives_transform: BoolProperty(
        name="Global Primitive Transform",
        description="Enable all_primitives_position / all_primitives_rotation global offset",
        default=False
    )
    all_primitives_position: FloatVectorProperty(
        name="All Primitives Position",
        description="all_primitives_position x y z — global offset for all primitives",
        default=(0.0, 0.0, 0.0), size=3
    )
    all_primitives_rotation: FloatVectorProperty(
        name="All Primitives Rotation",
        description="all_primitives_rotation x y z — global rotation for all primitives (degrees)",
        default=(0.0, 0.0, 0.0), size=3
    )

    # ── Export path (for Save .FRACT) ──
    export_path: StringProperty(
        name="Export Path",
        description="Path to save .fract file",
        default="//mdb_scene.fract",
        subtype='FILE_PATH'
    )


# ══════════════════════════════════════════════════════════════════
# GEOMETRY → MDB PARAMETER MAPPING
# ══════════════════════════════════════════════════════════════════

def get_geometry_params(obj, prim_type):
    """
    Extract MDB geometry parameters from Blender object scale.

    Blender default primitive dimensions (before scaling):
      UV Sphere:   radius = 1
      Cube:        2×2×2  (1 unit each side from center)
      Cylinder:    radius = 1, height = 2
      Cone:        radius = 1, height = 2
      Torus:       major_radius = 1, minor_radius = 0.25
      Circle:      radius = 1
      Plane:       2×2
      Ellipsoid:   (use UV sphere + non-uniform scale)

    Returns a list of (param_suffix, value_string) tuples.
    """
    s = obj.scale
    props = obj.mdb
    params = []

    if prim_type == 'sphere':
        # Uniform scale → radius. Use max of xyz for safety with non-uniform scale.
        radius = max(abs(s.x), abs(s.y), abs(s.z))
        params.append(('radius', f6(radius)))

    elif prim_type == 'box':
        # Default cube is 2×2×2, so actual size = scale * 2
        sx = abs(s.x) * 2
        sy = abs(s.y) * 2
        sz = abs(s.z) * 2
        params.append(('size', f"{f6(sx)} {f6(sy)} {f6(sz)}"))

    elif prim_type == 'cylinder':
        # Default cylinder: radius=1 in XY, height=2 along Z
        radius = max(abs(s.x), abs(s.y))
        height = abs(s.z) * 2
        params.append(('radius', f6(radius)))
        params.append(('height', f6(height)))

    elif prim_type == 'cone':
        # Default cone: radius=1, height=2 along Z
        radius = max(abs(s.x), abs(s.y))
        height = abs(s.z) * 2
        params.append(('radius', f6(radius)))
        params.append(('height', f6(height)))

    elif prim_type == 'torus':
        # Default torus: major_radius=1, minor_radius=0.25
        # MDB: _radius = ring radius, _wall_thickness = tube radius
        ring_radius = max(abs(s.x), abs(s.y))
        # tube size comes from wall_thickness property (user-controlled)
        params.append(('radius', f6(ring_radius)))
        # wall_thickness emitted below in shared params section

    elif prim_type == 'circle':
        radius = max(abs(s.x), abs(s.y))
        params.append(('radius', f6(radius)))

    elif prim_type == 'plane':
        # Infinite plane — no size params, only wall_thickness (emitted below)
        pass

    elif prim_type == 'ellipsoid':
        # Use all 3 scale components as size x y z
        params.append(('size', f"{f6(abs(s.x))} {f6(abs(s.y))} {f6(abs(s.z))}"))

    elif prim_type == 'prism':
        # Use custom properties for prism geometry
        # Scale Z = extrusion height, scale XY = triangle scale
        tri_h = props.trangle_height * max(abs(s.x), abs(s.y))
        ext_h = abs(s.z) * 2
        params.append(('prism_angle', f6(props.prism_angle)))
        params.append(('trangle_height', f6(tri_h)))  # note: MDB source typo preserved
        params.append(('height', f6(ext_h)))

    elif prim_type == 'rectangle':
        # Blender default Plane: 2×2 in local XY plane (Z-up world, lies flat)
        # MDB rectangle: _width = X axis, _height = Y axis
        # Blender scale.x → MDB width, scale.y → MDB height
        # Multiply by 2 because Blender default plane goes from -1 to +1 (2 units total)
        width  = abs(s.x) * 2   # MDB _width
        height = abs(s.y) * 2   # MDB _height (Y in Blender = Y in MDB, both Z-up)
        params.append(('width',  f6(width)))
        params.append(('height', f6(height)))

    elif prim_type == 'water':
        wave_len  = props.water_length  * max(abs(s.x), abs(s.z))
        amplitude = props.water_amplitude * abs(s.z)
        params.append(('length',             f6(wave_len)))
        params.append(('relative_amplitude', f6(amplitude)))
        params.append(('iterations',         str(props.water_iterations)))
        if abs(props.water_anim_speed - 1.0) > 0.001:
            params.append(('anim_speed',            f6(props.water_anim_speed)))
        if abs(props.water_anim_prog - 1.0) > 0.001:
            params.append(('anim_progression_speed', f6(props.water_anim_prog)))

    return params


def get_rotation_params(obj):
    """
    Convert Blender Euler XYZ rotation → Mandelbulber ZXY rotation.

    Blender: Z-up, Euler order XYZ (rx=X pitch, ry=Y roll, rz=Z yaw)
    Mandelbulber: Z-up, rotation order ZXY
      alpha = Z rotation  → obj.rotation_euler.z
      beta  = X rotation  → obj.rotation_euler.x
      gamma = Y rotation  → obj.rotation_euler.y

    Since both are Z-up, NO coordinate axis remapping needed.
    Just reorder the Euler components.
    """
    e = obj.rotation_euler
    alpha = math.degrees(e.z)   # MDB alpha = Z
    beta  = math.degrees(e.x)   # MDB beta  = X
    gamma = math.degrees(e.y)   # MDB gamma = Y
    return f6(alpha), f6(beta), f6(gamma)


# ══════════════════════════════════════════════════════════════════
# FRACT GENERATOR
# ══════════════════════════════════════════════════════════════════

def generate_fract(context):
    """
    Main export function — iterates all scene objects tagged as MDB primitives,
    generates a valid Mandelbulber 2.34 .fract settings string.
    """
    scene  = context.scene
    sprops = scene.mdb

    # Collect tagged primitive objects, sorted by type for clean output
    prim_objects = [
        obj for obj in scene.objects
        if obj.mdb.prim_type != 'none' and not obj.hide_viewport
    ]

    # Count per type for indexing (primitive_sphere_1, sphere_2, etc.)
    type_counts = {}

    # Check if any non-OR boolean operator is used
    needs_bool = any(obj.mdb.bool_op != '0' for obj in prim_objects)

    lines = [
        "# Mandelbulber settings file",
        f"# version {VERSION}",
        "# only modified parameters",
        "[main_parameters]",
    ]

    # ── Scene-level params ──
    if sprops.ambient_occlusion:
        lines.append("ambient_occlusion_enabled true;")

    # CRITICAL: hide the bounding box from rendering as geometry
    # When formula_1=0 (primitives only), MDB renders limit box as solid planes without this
    lines.append("all_primitives_invisible_alpha true;")

    if needs_bool:
        lines.append("boolean_operators true;")

    # Camera — use active camera if present
    cam = scene.camera
    if cam:
        cp         = cam.location
        cam_matrix = cam.matrix_world
        cam_fwd    = -cam_matrix.col[2].xyz.normalized()  # Blender camera = -Z forward
        cam_up     =  cam_matrix.col[1].xyz.normalized()  # camera up = +Y local

        # Compute look distance: distance from camera to nearest tagged primitive centroid
        # Falls back to camera clip_end * 0.1 if no primitives
        if prim_objects:
            dists = []
            for o in prim_objects:
                d = (o.location - cp).length
                if d > 0.001:
                    dists.append(d)
            look_dist = min(dists) if dists else 5.0
        else:
            clip_end  = cam.data.clip_end if cam.data else 50.0
            look_dist = min(clip_end * 0.1, 20.0)
        look_dist = max(look_dist, 0.1)

        tgt = cp + cam_fwd * look_dist

        lines.append(f"camera {f6(cp.x)} {f6(cp.y)} {f6(cp.z)};")
        lines.append(f"camera_distance_to_target {f6(look_dist)};")
        # camera_rotation: MDB computes this from camera/target/top vectors.
        # We supply 0 0 0 and let camera_top carry the orientation.
        lines.append("camera_rotation 0 0 0;")
        lines.append(f"camera_top {f6(cam_up.x)} {f6(cam_up.y)} {f6(cam_up.z)};")
        lines.append(f"target {f6(tgt.x)} {f6(tgt.y)} {f6(tgt.z)};")

        # view_distance_max
        if sprops.override_view_distance:
            lines.append(f"view_distance_max {f6(sprops.view_distance_max)};")
        else:
            view_dist = min(cam.data.clip_end if cam.data else 50.0, 300.0)
            lines.append(f"view_distance_max {f6(view_dist)};")
    else:
        # No camera — look down -Y at origin from a sensible distance
        # Find scene extent from tagged primitives
        if prim_objects:
            max_dist = max((o.location.length for o in prim_objects), default=3.0)
            cam_dist = max(max_dist * 2.5, 3.0)
        else:
            cam_dist = 8.0
        lines.append(f"camera 0 {f6(-cam_dist)} {f6(cam_dist * 0.3)};")
        lines.append(f"camera_distance_to_target {f6(cam_dist)};")
        lines.append("camera_rotation 0 0 0;")
        lines.append("camera_top 0 0 1;")
        lines.append("target 0 0 0;")
        lines.append(f"view_distance_max {f6(sprops.view_distance_max if sprops.override_view_distance else cam_dist * 10)};")

    lines.append(f"DE_factor {f6(sprops.de_factor)};")
    lines.append(f"detail_level {f6(sprops.detail_level)};")
    lines.append(f"formula_1 {sprops.formula_1};")
    lines.append("keyframe_last_to_render 0;")

    if sprops.limits_enabled:
        ls = f6(sprops.limit_size)
        lines.append(f"limit_max {ls} {ls} {ls};")
        lines.append(f"limit_min -{ls} -{ls} -{ls};")
        lines.append("limits_enabled true;")

    lines.append("mat1_is_defined true;")

    if sprops.raytraced_reflections:
        lines.append("raytraced_reflections true;")

    # Global primitive transform
    if sprops.use_all_primitives_transform:
        ap = sprops.all_primitives_position
        ar = sprops.all_primitives_rotation
        lines.append(f"all_primitives_position {f6(ap.x)} {f6(ap.y)} {f6(ap.z)};")
        lines.append(f"all_primitives_rotation {f6(ar.x)} {f6(ar.y)} {f6(ar.z)};")

    lines.append("")

    # ── Per-primitive params ──
    for obj in prim_objects:
        props = obj.mdb
        t     = props.prim_type

        # Assign type index
        type_counts[t] = type_counts.get(t, 0) + 1
        idx = type_counts[t]
        pfx = f"primitive_{t}_{idx}"

        # Core always-written params
        lines.append(f"{pfx}_enabled true;")
        if props.empty:
            lines.append(f"{pfx}_empty true;")
        if props.bool_op != '0':
            lines.append(f"{pfx}_boolean_operator {props.bool_op};")
        if props.calc_order != 1:
            lines.append(f"{pfx}_calculation_order {props.calc_order};")

        # Position — Blender Z-up = MDB Z-up, no remap needed!
        loc = obj.location
        lines.append(f"{pfx}_position {f6(loc.x)} {f6(loc.y)} {f6(loc.z)};")

        # Rotation — reorder Euler XYZ → ZXY for MDB
        alpha, beta, gamma = get_rotation_params(obj)
        lines.append(f"{pfx}_rotation {alpha} {beta} {gamma};")

        if props.material_id != 1:
            lines.append(f"{pfx}_material_id {props.material_id};")

        # Type-specific geometry params
        geom_params = get_geometry_params(obj, t)
        for suffix, value in geom_params:
            lines.append(f"{pfx}_{suffix} {value};")

        # Wall thickness (emitted for all types where relevant)
        # Always emit for torus (tube radius), and for others if non-default
        if t == 'torus' or (t not in ('plane', 'water') and abs(props.wall_thickness - 0.05) > 0.001):
            lines.append(f"{pfx}_wall_thickness {f6(props.wall_thickness)};")
        elif t == 'plane':
            lines.append(f"{pfx}_wall_thickness {f6(props.wall_thickness)};")

        # Smooth DE Combine
        if props.sdf_enable:
            lines.append(f"{pfx}_smooth_de_combine_enable true;")
            lines.append(f"{pfx}_smooth_de_combine_distance {f6(props.sdf_distance)};")

        # Repeat (only if non-zero)
        rx, ry, rz = props.repeat
        if abs(rx) > 0.0001 or abs(ry) > 0.0001 or abs(rz) > 0.0001:
            lines.append(f"{pfx}_repeat {f6(rx)} {f6(ry)} {f6(rz)};")

        lines.append("")  # blank line between primitives

    if not prim_objects:
        lines.append("# No primitives tagged — select objects and set MDB type in N-panel")
        lines.append("")

    return "\n".join(lines)


# ══════════════════════════════════════════════════════════════════
# OPERATORS
# ══════════════════════════════════════════════════════════════════

class MDB_OT_CopyFract(Operator):
    """Copy Mandelbulber .fract settings to clipboard"""
    bl_idname  = "mdb.copy_fract"
    bl_label   = "Copy .FRACT to Clipboard"
    bl_options = {'REGISTER'}

    def execute(self, context):
        fract_text = generate_fract(context)
        context.window_manager.clipboard = fract_text
        n = sum(1 for o in context.scene.objects if o.mdb.prim_type != 'none' and not o.hide_viewport)
        self.report({'INFO'}, f"MDB: Copied {n} primitive(s) to clipboard — paste in Mandelbulber via File > Load settings from clipboard")
        return {'FINISHED'}


class MDB_OT_SaveFract(Operator):
    """Save Mandelbulber .fract file to disk"""
    bl_idname  = "mdb.save_fract"
    bl_label   = "Save .FRACT File"
    bl_options = {'REGISTER'}

    filepath: StringProperty(subtype='FILE_PATH')
    filter_glob: StringProperty(default="*.fract", options={'HIDDEN'})

    def invoke(self, context, event):
        # Pre-fill with scene name
        name = bpy.path.clean_name(context.scene.name)
        self.filepath = f"//{name}.fract"
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        fract_text = generate_fract(context)
        path = bpy.path.abspath(self.filepath)
        if not path.endswith('.fract'):
            path += '.fract'
        try:
            with open(path, 'w', encoding='utf-8') as f:
                f.write(fract_text)
            n = sum(1 for o in context.scene.objects if o.mdb.prim_type != 'none' and not o.hide_viewport)
            self.report({'INFO'}, f"MDB: Saved {n} primitive(s) to {path}")
        except Exception as e:
            self.report({'ERROR'}, f"MDB: Failed to save — {e}")
            return {'CANCELLED'}
        return {'FINISHED'}


class MDB_OT_PreviewFract(Operator):
    """Show generated .fract in a popup text window"""
    bl_idname  = "mdb.preview_fract"
    bl_label   = "Preview .FRACT Output"
    bl_options = {'REGISTER'}

    def execute(self, context):
        fract_text = generate_fract(context)
        # Write to a Blender text block for inspection
        txt_name = "MDB_preview.fract"
        if txt_name in bpy.data.texts:
            bpy.data.texts[txt_name].clear()
        else:
            bpy.data.texts.new(txt_name)
        bpy.data.texts[txt_name].write(fract_text)
        # Try to open in text editor
        for area in context.screen.areas:
            if area.type == 'TEXT_EDITOR':
                area.spaces.active.text = bpy.data.texts[txt_name]
                break
        self.report({'INFO'}, f"MDB: Preview written to '{txt_name}' text block")
        return {'FINISHED'}


class MDB_OT_TagSelected(Operator):
    """Quick-tag selected objects as MDB primitives by auto-detecting mesh type"""
    bl_idname  = "mdb.tag_selected"
    bl_label   = "Auto-Tag Selected"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        tagged = 0
        for obj in context.selected_objects:
            if obj.type != 'MESH':
                continue
            # Auto-detect from Blender mesh name patterns
            detected = _detect_prim_type(obj)
            if detected:
                obj.mdb.prim_type = detected
                tagged += 1
        self.report({'INFO'}, f"MDB: Tagged {tagged} object(s)")
        return {'FINISHED'}


class MDB_OT_TagAll(Operator):
    """Auto-tag ALL scene mesh objects as MDB primitives"""
    bl_idname  = "mdb.tag_all"
    bl_label   = "Auto-Tag All Scene Objects"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        tagged = 0
        for obj in context.scene.objects:
            if obj.type != 'MESH' or obj.mdb.prim_type != 'none':
                continue
            detected = _detect_prim_type(obj)
            if detected:
                obj.mdb.prim_type = detected
                tagged += 1
        self.report({'INFO'}, f"MDB: Tagged {tagged} object(s)")
        return {'FINISHED'}


class MDB_OT_ClearTag(Operator):
    """Remove MDB primitive tag from selected objects"""
    bl_idname  = "mdb.clear_tag"
    bl_label   = "Clear MDB Tag"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        for obj in context.selected_objects:
            obj.mdb.prim_type = 'none'
        return {'FINISHED'}


def _detect_prim_type(obj):
    """
    Heuristic: detect MDB primitive type from Blender mesh data name.

    CRITICAL MAPPING:
      Blender 'Plane' (finite 2x2 quad) → MDB 'rectangle' (_width, _height)
      MDB 'plane' (infinite plane)       → only if explicitly named 'mdb_plane' or 'infinite_plane'

    Blender names default meshes predictably: 'Sphere', 'Cube', 'Cylinder', etc.
    """
    name     = obj.data.name.lower() if obj.data else ""
    obj_name = obj.name.lower()
    combined = name + " " + obj_name

    # Explicit infinite plane override (user must name it this way intentionally)
    if 'infinite_plane' in combined or 'mdb_plane' in combined:
        return 'plane'

    # Standard mesh name detection
    if 'sphere'    in combined: return 'sphere'
    if 'cube'      in combined: return 'box'
    if 'cylinder'  in combined: return 'cylinder'
    if 'cone'      in combined: return 'cone'
    if 'torus'     in combined: return 'torus'
    if 'circle'    in combined: return 'circle'
    if 'ellipsoid' in combined: return 'ellipsoid'
    if 'prism'     in combined: return 'prism'
    if 'rectangle' in combined or 'rect' in combined: return 'rectangle'
    if 'water'     in combined: return 'water'

    # KEY FIX: Blender 'Plane' mesh → MDB rectangle (finite, has width/height)
    # NOT MDB 'plane' which is infinite
    if 'plane' in combined: return 'rectangle'

    # Fallback: guess from vertex count (default Blender primitives)
    vc = len(obj.data.vertices) if obj.data else 0
    if   vc == 4:            return 'rectangle'  # Blender default Plane (2×2, 4 verts)
    elif vc == 8:            return 'box'         # Blender default Cube
    elif vc == 32:           return 'circle'      # Blender default Circle (32-vert)
    elif vc in (482, 512):   return 'sphere'      # Blender default UV Sphere
    elif vc in (64, 66, 96): return 'cylinder'    # Blender default Cylinder
    elif vc in (33, 65):     return 'cone'        # Blender default Cone
    elif vc in (576, 288):   return 'torus'       # Blender default Torus

    return None  # couldn't detect — user must set manually


# ══════════════════════════════════════════════════════════════════
# PANELS
# ══════════════════════════════════════════════════════════════════

class MDB_PT_ObjectPanel(Panel):
    """N-panel sidebar — per-object MDB primitive settings"""
    bl_label       = "MDB Primitive"
    bl_idname      = "MDB_PT_object"
    bl_space_type  = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category    = "MDB"

    @classmethod
    def poll(cls, context):
        return context.active_object is not None and context.active_object.type == 'MESH'

    def draw(self, context):
        layout = self.layout
        obj    = context.active_object
        props  = obj.mdb

        # ── Type selector ──
        box = layout.box()
        box.label(text="Primitive Type", icon='MESH_DATA')
        box.prop(props, "prim_type", text="")

        if props.prim_type == 'none':
            layout.label(text="Set type above to export", icon='INFO')
            row = layout.row()
            row.operator("mdb.tag_selected", text="Auto-Detect Type", icon='SHADERFX')
            return

        # Warn if user picked infinite plane but object looks like a finite quad
        if props.prim_type == 'plane':
            vc = len(obj.data.vertices) if obj.data else 0
            if vc <= 4:
                box = layout.box()
                box.alert = True
                box.label(text="Blender Plane → use Rectangle!", icon='ERROR')
                box.label(text="'Plane (∞)' is MDB infinite plane.")
                box.operator("mdb.tag_selected", text="Switch to Rectangle", icon='MESH_PLANE')

        # ── Identity ──
        box = layout.box()
        box.label(text="Identity", icon='OBJECT_DATA')
        col = box.column(align=True)
        col.prop(props, "enabled")
        col.prop(props, "empty")
        col.prop(props, "material_id")
        col.prop(props, "calc_order")
        box.prop(props, "bool_op", text="Boolean")

        # ── Transform info (read-only display) ──
        box = layout.box()
        box.label(text="Transform (edit in viewport)", icon='ORIENTATION_GLOBAL')
        loc = obj.location
        box.label(text=f"Pos:  {loc.x:.3f}  {loc.y:.3f}  {loc.z:.3f}")
        e = obj.rotation_euler
        alpha = math.degrees(e.z)
        beta  = math.degrees(e.x)
        gamma = math.degrees(e.y)
        box.label(text=f"Rot (α β γ):  {alpha:.1f}°  {beta:.1f}°  {gamma:.1f}°")
        s = obj.scale
        box.label(text=f"Scale:  {s.x:.3f}  {s.y:.3f}  {s.z:.3f}")

        # ── Type-specific geometry ──
        if props.prim_type in ('prism',):
            box = layout.box()
            box.label(text="Prism Geometry", icon='MOD_TRIANGULATE')
            box.prop(props, "prism_angle")
            box.prop(props, "trangle_height")

        if props.prim_type == 'water':
            box = layout.box()
            box.label(text="Water Properties", icon='MOD_WAVE')
            box.prop(props, "water_length")
            box.prop(props, "water_amplitude")
            box.prop(props, "water_iterations")
            box.prop(props, "water_anim_speed")
            box.prop(props, "water_anim_prog")

        # ── Smooth DE Combine ──
        box = layout.box()
        row = box.row()
        row.prop(props, "sdf_enable", text="Smooth DE Combine")
        if props.sdf_enable:
            box.prop(props, "sdf_distance", text="Distance (k)")

        # ── Wall thickness ──
        box = layout.box()
        if props.prim_type == 'torus':
            box.label(text="Tube Radius (wall_thickness)", icon='MESH_TORUS')
        else:
            box.label(text="Wall Thickness", icon='MOD_SOLIDIFY')
        box.prop(props, "wall_thickness", text="")

        # ── Repeat ──
        box = layout.box()
        box.label(text="Repeat (0 = none)", icon='MOD_ARRAY')
        box.prop(props, "repeat", text="")

        # ── Quick operators ──
        layout.separator()
        layout.operator("mdb.clear_tag", text="Remove MDB Tag", icon='X')


class MDB_PT_ScenePanel(Panel):
    """N-panel sidebar — scene-level MDB export settings"""
    bl_label       = "MDB Scene Export"
    bl_idname      = "MDB_PT_scene"
    bl_space_type  = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category    = "MDB"

    def draw(self, context):
        layout = self.layout
        scene  = context.scene
        sprops = scene.mdb

        # ── Scene summary ──
        tagged = [o for o in scene.objects if o.mdb.prim_type != 'none' and not o.hide_viewport]
        box = layout.box()
        row = box.row()
        row.label(text=f"{len(tagged)} primitive(s) tagged", icon='SCENE_DATA')
        if len(tagged) == 0:
            box.label(text="No primitives — select objects,", icon='ERROR')
            box.label(text="set MDB type in Primitive tab")

        # ── Tagging helpers ──
        box = layout.box()
        box.label(text="Quick Tag", icon='SHADERFX')
        row = box.row(align=True)
        row.operator("mdb.tag_selected", text="Tag Selected", icon='RESTRICT_SELECT_OFF')
        row.operator("mdb.tag_all",      text="Tag All",      icon='SCENE')

        # ── Render settings ──
        box = layout.box()
        box.label(text="Render Settings", icon='RENDER_RESULT')
        box.prop(sprops, "de_factor")
        box.prop(sprops, "detail_level")
        box.prop(sprops, "formula_1")
        row = box.row()
        row.prop(sprops, "ambient_occlusion")
        row = box.row()
        row.prop(sprops, "raytraced_reflections")

        # View distance — most common cause of grey screen
        box2 = layout.box()
        box2.label(text="View Distance", icon='HIDE_OFF')
        row = box2.row()
        row.prop(sprops, "override_view_distance", text="Override")
        if sprops.override_view_distance:
            box2.prop(sprops, "view_distance_max", text="Max Distance")
        else:
            box2.label(text="Auto from camera clip_end", icon='INFO')

        # ── Limits ──
        box = layout.box()
        box.label(text="Bounding Box Limits", icon='CUBE')
        box.prop(sprops, "limits_enabled")
        if sprops.limits_enabled:
            box.prop(sprops, "limit_size")

        # ── Global primitive transform ──
        box = layout.box()
        box.prop(sprops, "use_all_primitives_transform",
                 text="Global Primitive Offset")
        if sprops.use_all_primitives_transform:
            box.prop(sprops, "all_primitives_position", text="Position")
            box.prop(sprops, "all_primitives_rotation", text="Rotation °")

        # ── Export ──
        layout.separator()
        box = layout.box()
        box.label(text="Export", icon='EXPORT')

        # Big clipboard button
        row = box.row()
        row.scale_y = 1.8
        row.operator("mdb.copy_fract", text="⧉  Copy .FRACT to Clipboard", icon='COPYDOWN')

        # Save file
        row = box.row(align=True)
        row.operator("mdb.save_fract",    text="Save .FRACT File",   icon='FILE_TICK')
        row.operator("mdb.preview_fract", text="Preview",            icon='TEXT')

        # Version note
        layout.separator()
        layout.label(text=f"MDB v{VERSION} · Z-up, no remap needed", icon='INFO')
        layout.label(text="Phase 2: Material export coming soon")


# ══════════════════════════════════════════════════════════════════
# REGISTRATION
# ══════════════════════════════════════════════════════════════════

classes = [
    # Property groups
    MDB_PrimitiveProps,
    MDB_SceneProps,
    # Operators
    MDB_OT_CopyFract,
    MDB_OT_SaveFract,
    MDB_OT_PreviewFract,
    MDB_OT_TagSelected,
    MDB_OT_TagAll,
    MDB_OT_ClearTag,
    # Panels
    MDB_PT_ObjectPanel,
    MDB_PT_ScenePanel,
]


def register():
    for cls in classes:
        bpy.utils.register_class(cls)

    # Attach property groups
    bpy.types.Object.mdb = bpy.props.PointerProperty(type=MDB_PrimitiveProps)
    bpy.types.Scene.mdb  = bpy.props.PointerProperty(type=MDB_SceneProps)

    print(f"[MDB Exporter] Registered — v{'.'.join(str(v) for v in bl_info['version'])}")


def unregister():
    # Remove property groups first
    del bpy.types.Object.mdb
    del bpy.types.Scene.mdb

    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)

    print("[MDB Exporter] Unregistered")


if __name__ == "__main__":
    register()
