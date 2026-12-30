# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright (c) 2026 ed3n
"""Eyes: iris and pupil on the eyeballs of the head material.

CS2's character shader (``F_EYEBALLS``) does not keep the iris in the head
texture: the eyeballs there are plain white. The shader projects an eye
texture (``g_tEyeAlbedo1``, sclera + iris) onto the eyeball where the eye
mask (``g_tEyeMask1``, red) is set, sized by eyeball radius and iris size,
and draws the pupil itself. The glTF export drops all of that.

cs.agent rebuilds it once per template (shared by every spawned copy):

* a UV map ``cs_agent_eye`` on the head mesh: each eyeball (the two
  front-most mask islands) is projected straight from the front, centered
  on the eye opening, scaled by ``g_flEyeBallRadius1`` (inches) and
  ``g_flEyeIrisSize1``, shifted outward by ``g_flEyeBallWalleye[LR]1``.
  It lives on the vertices, so it follows posing and animation.
* in the head material::

      eye UV --> Eye texture --> Hue/Saturation (iris only) --> pupil (dark disc)
      UV --> Eye mask (R) ------------------------------------> mix into Base Color,
                                                                 wet roughness

Gaze: like in the game the eyeballs are not skinned to their bones (all
weight on ``head_0``); the shader moves the iris. cs.agent does the same
with the ``eye_target`` bone every CS2 agent rig has: drivers on each mesh
part compute the direction from each eyeball to ``eye_target`` in the head's
rest frame and store it as ``cs_agent_gaze_l`` / ``_r`` on the object; the
material shifts the eye UV by it. Move ``eye_target`` in pose mode (it
follows the head) to make the agent look somewhere. Simple driver
expressions only, so it works without "Auto Run Python Scripts".
"""

import math

import bpy

UV_EYE = "cs_agent_eye"
NODE_PREFIX = "cs_agent_eye_"
INCH = 0.0254
WET_ROUGHNESS = 0.06
PUPIL_COLOR = (0.006, 0.005, 0.005, 1.0)
PUPIL_SOFT = 0.012       # edge width of the pupil in eye-texture UV
FRONT_TOLERANCE = 0.015  # m: islands this far behind the front-most one still count
ATTR_SIDE = "cs_agent_eye_side"        # point attribute: 1 = left eyeball, 0 = right
PROP_CENTERS = "cs_agent_eye_centers"  # mesh: (left xyz, right xyz) eyeball centers
PROP_GAZE = {"L": "cs_agent_gaze_l", "R": "cs_agent_gaze_r"}  # object: (sin x, sin z, 0)
TARGET_BONE = "eye_target"


def is_eye_material(vmat):
    return bool(((vmat or {}).get("IntParams") or {}).get("F_EYEBALLS"))


def eye_params(vmat):
    floats = (vmat or {}).get("FloatParams") or {}

    def f(key, default):
        try:
            return float(floats.get(key, default))
        except (TypeError, ValueError):
            return default
    return {
        "radius": f("g_flEyeBallRadius1", 0.6) * INCH,
        "iris": max(f("g_flEyeIrisSize1", 1.0), 0.05),
        "pupil": f("g_flEyePupilSize1", 0.15),
        "walleye_l": f("g_flEyeBallWalleyeL1", 0.0),
        "walleye_r": f("g_flEyeBallWalleyeR1", 0.0),
        "hue": f("g_flEyeHueShift1", 0.0),
        "saturation": f("g_flEyeSaturation1", 1.0),
    }


def eye_uv(point, center, params, left):
    """Eye-texture UV of an object-space point on an eyeball (pure math,
    shared with the tests). ``left`` = the agent's left eye (+X)."""
    angle = math.radians(params["walleye_l"] if left else params["walleye_r"])
    outward = 1.0 if left else -1.0
    cx = center[0] + outward * params["radius"] * math.sin(angle)
    span = 2.0 * params["radius"] * params["iris"]
    return ((point[0] - cx) / span + 0.5, (point[2] - center[2]) / span + 0.5)


def gaze(eye, target):
    """(sin horizontal, sin vertical) of the look direction from ``eye`` to
    ``target`` (object space, Z up): what the drivers compute."""
    d = [target[k] - eye[k] for k in range(3)]
    length = math.sqrt(sum(v * v for v in d)) or 1.0
    return d[0] / length, d[2] / length


def gaze_shift(gaze_vec, params):
    """Eye-UV offset of the iris for a gaze (sin x, sin z): the iris moves
    radius * sin on the eyeball, the UV spans 2 * radius * iris."""
    k = 1.0 / (2.0 * params["iris"])
    return gaze_vec[0] * k, gaze_vec[1] * k


# ---------------------------------------------------------------------------
# Geometry
# ---------------------------------------------------------------------------

def _mask_sampler(image):
    import numpy as np
    w, h = image.size
    px = np.empty(w * h * 4, np.float32)
    image.pixels.foreach_get(px)
    red = px.reshape(h, w, 4)[:, :, 0]

    def sample(u, v):
        x = min(max(int((u % 1.0) * w), 0), w - 1)
        y = min(max(int((v % 1.0) * h), 0), h - 1)
        return float(red[y, x])
    return sample


def eyeball_islands(mesh, slot, mask_image):
    """[(face indices, bbox min, bbox max)] of the two front-most connected
    face groups of material ``slot`` that lie in the eye mask."""
    if not mesh.uv_layers:
        return []
    sample = _mask_sampler(mask_image)
    uv = mesh.uv_layers[0].data
    inside = set()
    for poly in mesh.polygons:
        if poly.material_index != slot:
            continue
        u = sum(uv[i].uv.x for i in poly.loop_indices) / poly.loop_total
        v = sum(uv[i].uv.y for i in poly.loop_indices) / poly.loop_total
        if sample(u, v) > 0.5:
            inside.add(poly.index)
    if not inside:
        return []
    # Connected groups via shared vertices.
    by_vert = {}
    for i in inside:
        for v in mesh.polygons[i].vertices:
            by_vert.setdefault(v, []).append(i)
    seen, islands = set(), []
    for start in inside:
        if start in seen:
            continue
        group, stack = [], [start]
        seen.add(start)
        while stack:
            f = stack.pop()
            group.append(f)
            for v in mesh.polygons[f].vertices:
                for n in by_vert[v]:
                    if n not in seen:
                        seen.add(n)
                        stack.append(n)
        cos = [mesh.vertices[v].co for f in group for v in mesh.polygons[f].vertices]
        lo = tuple(min(c[k] for c in cos) for k in range(3))
        hi = tuple(max(c[k] for c in cos) for k in range(3))
        islands.append((group, lo, hi))
    front = min(lo[1] for _g, lo, _hi in islands)
    near = [isl for isl in islands if isl[1][1] <= front + FRONT_TOLERANCE]
    near.sort(key=lambda isl: -len(isl[0]))
    return near[:2]


def project_uv(mesh, islands, params):
    """Write the eye UV map for ``islands`` (other loops stay at 0, 0 where
    the mask is 0 anyway)."""
    layer = mesh.uv_layers.get(UV_EYE)
    if layer is None:
        active = mesh.uv_layers.active_index
        layer = mesh.uv_layers.new(name=UV_EYE, do_init=False)
        if layer is None:  # 8 UV maps already
            return None
        mesh.uv_layers.active_index = active  # keep the texture UV active
    data = layer.data
    side = mesh.attributes.get(ATTR_SIDE)
    if side is None:
        side = mesh.attributes.new(ATTR_SIDE, "FLOAT", "POINT")
    centers = [0.0] * 6
    for faces, lo, hi in islands:
        center = tuple((lo[k] + hi[k]) / 2 for k in range(3))
        left = center[0] > 0
        # The eyeball center sits one radius behind the front of the cap.
        eye = (center[0], lo[1] + params["radius"], center[2])
        if left:
            centers[0:3] = eye
        else:
            centers[3:6] = eye
        for f in faces:
            poly = mesh.polygons[f]
            for li, vi in zip(poly.loop_indices, poly.vertices):
                data[li].uv = eye_uv(mesh.vertices[vi].co, center, params, left)
                side.data[vi].value = 1.0 if left else 0.0
    mesh[PROP_CENTERS] = centers
    return layer


# ---------------------------------------------------------------------------
# Material
# ---------------------------------------------------------------------------

def _node(tree, kind, name, loc, label=None):
    node = tree.nodes.new(kind)
    node.name = NODE_PREFIX + name
    node.label = label or ""
    node.location = loc
    return node


def _image(path, non_color=False):
    if not path:
        return None
    try:
        img = bpy.data.images.load(bpy.path.abspath(path), check_existing=True)
    except RuntimeError:
        return None
    if non_color:
        img.colorspace_settings.name = "Non-Color"
    return img


def has_eyes(mat):
    return mat is not None and mat.node_tree is not None and NODE_PREFIX + "mix" in mat.node_tree.nodes


def setup_material(mat, albedo, mask, params, uv_map):
    """Insert the eye chain into the head material (idempotent)."""
    if albedo is not None:
        # The sclera has alpha 0 in the texture. Straight alpha lets Cycles
        # premultiply on load and lose that colour (black sclera); channel
        # packed keeps colour and alpha apart, the alpha is the iris mask.
        albedo.alpha_mode = "CHANNEL_PACKED"
    if has_eyes(mat):
        return True
    tree = mat.node_tree
    bsdf = next((n for n in tree.nodes if n.type == "BSDF_PRINCIPLED"), None) if tree else None
    if bsdf is None:
        return False
    x, y = bsdf.location.x - 1300, bsdf.location.y + 900

    uv_eye = _node(tree, "ShaderNodeUVMap", "uv_raw", (x - 700, y))
    uv_eye.uv_map = UV_EYE
    # Gaze: per-object look direction of the eye this pixel belongs to.
    side = _node(tree, "ShaderNodeAttribute", "side", (x - 700, y + 360), "Left eye")
    side.attribute_type = "GEOMETRY"
    side.attribute_name = ATTR_SIDE
    gaze_nodes = {}
    for i, key in enumerate(("L", "R")):
        attr = _node(tree, "ShaderNodeAttribute", "gaze_" + key.lower(), (x - 700, y + 200 - 120 * i),
                     "Gaze " + key)
        attr.attribute_type = "OBJECT"
        attr.attribute_name = PROP_GAZE[key]
        gaze_nodes[key] = attr
    pick = _node(tree, "ShaderNodeMix", "gaze", (x - 480, y + 240), "Gaze")
    pick.data_type = "VECTOR"
    tree.links.new(side.outputs["Fac"], pick.inputs[0])
    tree.links.new(gaze_nodes["R"].outputs["Vector"], pick.inputs[4])
    tree.links.new(gaze_nodes["L"].outputs["Vector"], pick.inputs[5])
    scale = _node(tree, "ShaderNodeVectorMath", "gaze_scale", (x - 260, y + 240))
    scale.operation = "SCALE"
    scale.inputs["Scale"].default_value = -1.0 / (2.0 * params["iris"])
    tree.links.new(pick.outputs[1], scale.inputs[0])
    shifted = _node(tree, "ShaderNodeVectorMath", "uv", (x - 40, y), "Eye UV")
    shifted.operation = "ADD"
    tree.links.new(uv_eye.outputs["UV"], shifted.inputs[0])
    tree.links.new(scale.outputs["Vector"], shifted.inputs[1])
    uv_out = shifted.outputs["Vector"]

    tex = _node(tree, "ShaderNodeTexImage", "albedo", (x + 220, y), "Eye (iris)")
    tex.image = albedo
    tex.extension = "EXTEND"
    tree.links.new(uv_out, tex.inputs["Vector"])

    hue = _node(tree, "ShaderNodeHueSaturation", "hue", (x + 520, y + 60), "Iris hue")
    hue.inputs["Hue"].default_value = (0.5 + params["hue"] / (2 * math.pi)) % 1.0
    hue.inputs["Saturation"].default_value = params["saturation"]
    tree.links.new(tex.outputs["Color"], hue.inputs["Color"])
    iris = _node(tree, "ShaderNodeMix", "iris", (x + 740, y), "Iris only")
    iris.data_type = "RGBA"
    tree.links.new(tex.outputs["Alpha"], iris.inputs[0])
    tree.links.new(tex.outputs["Color"], iris.inputs[6])
    tree.links.new(hue.outputs["Color"], iris.inputs[7])

    # Pupil: dark disc around the texture center.
    dist = _node(tree, "ShaderNodeVectorMath", "dist", (x + 220, y - 300))
    dist.operation = "DISTANCE"
    dist.inputs[1].default_value = (0.5, 0.5, 0.0)
    tree.links.new(uv_out, dist.inputs[0])
    radius = params["pupil"] * 0.5
    edge = _node(tree, "ShaderNodeMapRange", "pupil", (x + 520, y - 300), "Pupil")
    edge.inputs["From Min"].default_value = radius - PUPIL_SOFT
    edge.inputs["From Max"].default_value = radius + PUPIL_SOFT
    edge.inputs["To Min"].default_value = 1.0
    edge.inputs["To Max"].default_value = 0.0
    tree.links.new(dist.outputs["Value"], edge.inputs["Value"])
    pupil = _node(tree, "ShaderNodeMix", "pupil_mix", (x + 960, y), "Pupil")
    pupil.data_type = "RGBA"
    tree.links.new(edge.outputs["Result"], pupil.inputs[0])
    tree.links.new(iris.outputs[2], pupil.inputs[6])
    pupil.inputs[7].default_value = PUPIL_COLOR

    # Mask in the head's own UV.
    uv_head = _node(tree, "ShaderNodeUVMap", "uv_head", (x, y - 560))
    uv_head.uv_map = uv_map
    mtex = _node(tree, "ShaderNodeTexImage", "mask", (x + 220, y - 560), "Eye mask")
    mtex.image = mask
    tree.links.new(uv_head.outputs["UV"], mtex.inputs["Vector"])
    sep = _node(tree, "ShaderNodeSeparateColor", "mask_r", (x + 520, y - 560))
    tree.links.new(mtex.outputs["Color"], sep.inputs["Color"])
    fac = sep.outputs["Red"]

    color_in = bsdf.inputs["Base Color"]
    mix = _node(tree, "ShaderNodeMix", "mix", (bsdf.location.x - 260, bsdf.location.y + 200), "Eyes")
    mix.data_type = "RGBA"
    if color_in.is_linked:
        link = color_in.links[0]
        tree.links.new(link.from_socket, mix.inputs[6])
        tree.links.remove(link)
    else:
        mix.inputs[6].default_value = color_in.default_value
    tree.links.new(pupil.outputs[2], mix.inputs[7])
    tree.links.new(fac, mix.inputs[0])
    tree.links.new(mix.outputs[2], color_in)

    rough_in = bsdf.inputs["Roughness"]
    wet = _node(tree, "ShaderNodeMix", "wet", (bsdf.location.x - 260, bsdf.location.y - 120), "Wet eyes")
    wet.data_type = "FLOAT"
    if rough_in.is_linked:
        link = rough_in.links[0]
        tree.links.new(link.from_socket, wet.inputs[2])
        tree.links.remove(link)
    else:
        wet.inputs[2].default_value = rough_in.default_value
    wet.inputs[3].default_value = WET_ROUGHNESS
    tree.links.new(fac, wet.inputs[0])
    tree.links.new(wet.outputs[0], rough_in)
    return True


def setup_object(obj, vmat_of, lookup):
    """Eyes for every eyeball material of a (template) mesh object.
    ``vmat_of(mat)`` reads the CS2 material, ``lookup(vtex)`` resolves an
    exported texture to a file. Returns warnings."""
    warnings = []
    mesh = obj.data
    uv_map = mesh.uv_layers[0].name if mesh.uv_layers else "UVMap"
    for slot, mat in enumerate(mesh.materials):
        vmat = vmat_of(mat)
        if not is_eye_material(vmat):
            continue
        tex = (vmat.get("TextureParams") or {})
        albedo = _image(lookup(tex.get("g_tEyeAlbedo1", "")))
        mask = _image(lookup(tex.get("g_tEyeMask1", "")), non_color=True)
        if albedo is None or mask is None:
            warnings.append(f"{mat.name}: eye textures missing, export the library again")
            continue
        params = eye_params(vmat)
        islands = eyeball_islands(mesh, slot, mask)
        if not islands:
            warnings.append(f"{mat.name}: no eyeballs found in the eye mask")
            continue
        if project_uv(mesh, islands, params) is None:
            warnings.append(f"{obj.name}: no free UV map for the eyes")
            continue
        setup_material(mat, albedo, mask, params, uv_map)
    return warnings


# ---------------------------------------------------------------------------
# Gaze drivers (per spawned agent)
# ---------------------------------------------------------------------------

def _linear(const, coefs):
    """Short linear driver expression ``const + a*lx + b*ly + c*lz``: zero
    terms dropped, unit factors written bare (driver expressions are cut
    at 256 characters)."""
    out = f"{const:.4f}"
    for name, k in zip(("lx", "ly", "lz"), coefs):
        if abs(k) < 1e-4:
            continue
        sign = "-" if k < 0 else "+"
        k = abs(k)
        out += f"{sign}{name}" if abs(k - 1.0) < 1e-4 else f"{sign}{k:.4f}*{name}"
    return f"({out})"


def gaze_expressions(eye, rest, rot):
    """Driver expressions (horizontal, vertical) of the gaze of one eye:
    direction from ``eye`` to eye_target, whose position in the rest frame
    is ``rest + rot @ (lx, ly, lz)`` (its local pose location)."""
    d = [_linear(rest[a] - eye[a], rot[a]) for a in range(3)]
    length = f"sqrt(pow({d[0]},2)+pow({d[1]},2)+pow({d[2]},2))"
    return f"{d[0]}/{length}", f"{d[2]}/{length}"


def _clear_gaze(obj):
    anim = obj.animation_data
    if anim is None:
        return
    paths = {f'["{key}"]' for key in PROP_GAZE.values()}
    for fc in [fc for fc in anim.drivers if fc.data_path in paths]:
        anim.drivers.remove(fc)


def setup_gaze(root, objects):
    """Drivers from ``root``'s eye_target bone to the gaze properties of
    every object in ``objects`` that has eyes. Returns the number of objects
    wired. Safe to call again (drivers are replaced)."""
    arm = root.data if root is not None and root.type == "ARMATURE" else None
    bone = arm.bones.get(TARGET_BONE) if arm is not None else None
    if bone is None:
        return 0
    rest = tuple(bone.head_local)
    rot = [tuple(row) for row in bone.matrix_local.to_3x3()]
    count = 0
    for obj in objects:
        if obj.type != "MESH" or UV_EYE not in obj.data.uv_layers:
            continue
        centers = obj.data.get(PROP_CENTERS)
        if centers is None or len(centers) != 6:
            continue
        _clear_gaze(obj)
        for key, eye in (("L", tuple(centers[0:3])), ("R", tuple(centers[3:6]))):
            obj[PROP_GAZE[key]] = (0.0, 0.0, 0.0)
            for index, expr in enumerate(gaze_expressions(eye, rest, rot)):
                fc = obj.driver_add(f'["{PROP_GAZE[key]}"]', index)
                drv = fc.driver
                drv.type = "SCRIPTED"
                drv.expression = expr
                for name, kind in (("lx", "LOC_X"), ("ly", "LOC_Y"), ("lz", "LOC_Z")):
                    var = drv.variables.new()
                    var.name = name
                    var.type = "TRANSFORMS"
                    t = var.targets[0]
                    t.id = root
                    t.bone_target = TARGET_BONE
                    t.transform_type = kind
                    t.transform_space = "LOCAL_SPACE"
        count += 1
    return count
