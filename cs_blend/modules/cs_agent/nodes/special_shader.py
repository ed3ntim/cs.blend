# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright (c) 2026 ed3n
"""Special shaders on agents: rain (de_train) and frost (de_cbble).

CS2 does not use extra materials for these effects: the character shader
(``csgo_character``) reads per-object values the game sets while the
player stands in the rain or the frost, and textures from the map. The
formulas match cs.weapon's ``nodes/special_shader.py`` (weapon and glove
shader), with the terms only the character shader has. Decompiled
(``csgo_character`` ps, static combo 0)::

    pos   = object space position (inches), feet at z = 0

Rain (``g_flRainExposureToSkyWetness``, ``g_flRainExposureLocalTimer``,
``g_flWaterHeightMinOs`` / ``MaxOs``: water the agent stands in)::

    water = min < max ? 1 - smoothstep(min, max + 4, pos.z) + max * 0.02 : 0
    W     = sat(water + ToSkyWetness) * 1.1 * coverage
    phase = T.b + pos.x * 0.01
    (drops, darkening, gloss and drop normal as on weapons, with W)

Frost (``g_vFrostState``, no heat source on characters)::

    Q     = mix(Q_weapon, 1, 1 - smoothstep(0, 24, pos.z))

i.e. everything below 24 inches (the lower legs and boots) is ready to
freeze at once, the rest grows as on weapons (rough parts first).

Left out as on weapons (albedo UV shift, the extra diffuse light on drops,
heat source, mip bias, the skin luminance detail) and the cloth mask of
the character shader, which cs.agent does not import: cloth counts as
rough only through its roughness. The water level is measured from the
agent's feet (``min`` = 0).

Materials stay shared between agents. Both groups sit in a material once
(rain, then frost, then the Principled BSDF) and read their strengths from
object attributes of the agent's parts; parts without them read 0, which
leaves the material as it was. The groups are only put in while an agent
in the file uses an effect.
"""

import math
import os

import bpy

from .expr import Graph

NONE, RAIN, FROST = "NONE", "RAIN", "FROST"
EFFECTS = (RAIN, FROST)
TEXTURE_KEYS = {RAIN: ("rain", "droplets"), FROST: ("frost", "frost")}  # catalog effect, role

RAIN_GROUP = "cs.agent Rain Shader"
FROST_GROUP = "cs.agent Frost Shader"
GROUP_VERSION = 1
VERSION_KEY = "cs_agent_special_shader_version"
DROPLETS_IMAGE = "cs2_water_droplets"
FROST_IMAGE = "cs2_frost"

PREFIX = "cs_agent_fx"            # every node this module puts into a material
NODE_RAIN = PREFIX + "_rain"
NODE_FROST = PREFIX + "_frost"
NODE_CLOCK = PREFIX + "_clock"   # Value node driven by the frame (seconds)

# object attributes on the agent's parts (Attribute node, type Object)
ATTR_ACTIVE = "cs_agent_fx_active"   # 1 while the agent uses an effect
ATTR_WETNESS = "cs_agent_rain_wetness"
ATTR_WATER = "cs_agent_rain_water"   # water level above the feet in meters
ATTR_TIME = "cs_agent_rain_time"
ATTR_SPEED = "cs_agent_rain_speed"
ATTR_ANIMATE = "cs_agent_rain_animate"
ATTR_FROST = "cs_agent_frost"
ATTR_LIMIT = "cs_agent_frost_limit"  # 1 while frost is on (the frost the item grows to)
ATTR_MELT = "cs_agent_frost_melt"
ATTRS = (ATTR_ACTIVE, ATTR_WETNESS, ATTR_WATER, ATTR_TIME, ATTR_SPEED, ATTR_ANIMATE,
         ATTR_FROST, ATTR_LIMIT, ATTR_MELT)

TILE_ATTRIBUTE = "cs_rain_tile"     # face attribute: 3 on faces with low UV density
TILE_THRESHOLD = 0.002              # UV area per square inch, from the shader
SCALE_ATTRIBUTE = "cs_frost_scale"  # face attribute: frost texture scale S
INCH = 0.0254
FEET_FROST = 24.0                   # inches: below this frost covers at once
FROST_COLOR = (0.8, 0.86, 0.92)
WEAPON_SKIN = "cs_weapon_skin"     # marks cs.weapon objects (gloves worn by the agent)
ROT = (0.798635542392730712890625, 0.6018149852752685546875)  # cos, sin of the second sample

RAIN_INPUTS = (
    ("Color", "NodeSocketColor", (0.5, 0.5, 0.5, 1.0)),
    ("Roughness", "NodeSocketFloat", 0.5),
    ("Normal", "NodeSocketVector", (0.0, 0.0, 0.0)),
    ("AO", "NodeSocketFloat", 1.0),
    ("Wetness", "NodeSocketFloat", 0.0),
    ("Water", "NodeSocketFloat", 0.0),
    ("Coverage", "NodeSocketFloat", 1.0),
    ("Time", "NodeSocketFloat", 0.0),
    ("Speed", "NodeSocketFloat", 1.0),
    ("UV", "NodeSocketVector", (0.0, 0.0, 0.0)),
    ("Tile", "NodeSocketFloat", 1.0),
    ("Position", "NodeSocketVector", (0.0, 0.0, 0.0)),
)
RAIN_OUTPUTS = (("Color", "NodeSocketColor"), ("Roughness", "NodeSocketFloat"), ("Normal", "NodeSocketVector"))

FROST_INPUTS = (
    ("Color", "NodeSocketColor", (0.5, 0.5, 0.5, 1.0)),
    ("Roughness", "NodeSocketFloat", 0.5),
    ("Metallic", "NodeSocketFloat", 0.0),
    ("Normal", "NodeSocketVector", (0.0, 0.0, 0.0)),
    ("AO", "NodeSocketFloat", 1.0),
    ("Frost", "NodeSocketFloat", 0.0),
    ("Limit", "NodeSocketFloat", 0.0),
    ("Melt", "NodeSocketFloat", 0.0),
    ("Detail", "NodeSocketFloat", 0.5),
    ("UV", "NodeSocketVector", (0.0, 0.0, 0.0)),
    ("Scale", "NodeSocketFloat", 4.0),
    ("Position", "NodeSocketVector", (0.0, 0.0, 0.0)),
)
FROST_OUTPUTS = RAIN_OUTPUTS + (("Metallic", "NodeSocketFloat"),)

BSDF = ("Base Color", "Roughness", "Normal", "Metallic")
GROUP_SOCKET = {"Base Color": "Color", "Roughness": "Roughness", "Normal": "Normal", "Metallic": "Metallic"}


# ---------------------------------------------------------------------------
# Textures
# ---------------------------------------------------------------------------

def texture_path(effect):
    """The effect's texture in the loaded libraries ("" if none has one)."""
    from ..library import registry
    key, role = TEXTURE_KEYS.get(effect, ("", ""))
    shaders = getattr(registry.get_catalog(), "special_shaders", {}) or {}
    return (shaders.get(key) or {}).get(role, "")


def available(effect):
    if effect in EFFECTS:
        path = texture_path(effect)
        return bool(path) and os.path.isfile(path)
    return effect == NONE


def effect_image(effect, path=None):
    """The effect's texture as a data image (loaded once), None if missing."""
    name = DROPLETS_IMAGE if effect == RAIN else FROST_IMAGE
    path = path or texture_path(effect)
    img = bpy.data.images.get(name)
    if img is None:
        if not path or not os.path.isfile(path):
            return None
        img = bpy.data.images.load(path, check_existing=False)
        img.name = name
    elif path and os.path.isfile(path) and bpy.path.abspath(img.filepath) != path:
        img.filepath = path
        img.reload()
    img.colorspace_settings.name = "Non-Color"  # normals, phase, masks: data
    img.alpha_mode = "CHANNEL_PACKED"
    return img


# ---------------------------------------------------------------------------
# Groups
# ---------------------------------------------------------------------------

def _new_group(name, inputs, outputs):
    old = bpy.data.node_groups.get(name)
    if old is not None:
        old.name = f"{name} (v{old.get(VERSION_KEY, 0)})"
    tree = bpy.data.node_groups.new(name, "ShaderNodeTree")
    tree[VERSION_KEY] = GROUP_VERSION
    for sock_name, typ, default in inputs:
        tree.interface.new_socket(sock_name, in_out="INPUT", socket_type=typ).default_value = default
    for sock_name, typ in outputs:
        tree.interface.new_socket(sock_name, in_out="OUTPUT", socket_type=typ)
    return tree


def _current(name, images, image):
    tree = bpy.data.node_groups.get(name)
    if tree is None or tree.get(VERSION_KEY) != GROUP_VERSION:
        return None
    for node_name in images:
        tex = tree.nodes.get(node_name)
        if tex is not None and image is not None and tex.image is not image:
            tex.image = image
    return tree


def rain_group(image=None):
    """The rain node group (created or updated to GROUP_VERSION)."""
    image = image if image is not None else effect_image(RAIN)
    tree = _current(RAIN_GROUP, ("droplets",), image)
    if tree is None:
        tree = _new_group(RAIN_GROUP, RAIN_INPUTS, RAIN_OUTPUTS)
        _build_rain(tree, image)
    return tree


def frost_group(image=None):
    """The frost node group (created or updated to GROUP_VERSION)."""
    image = image if image is not None else effect_image(FROST)
    tree = _current(FROST_GROUP, ("frost_a", "frost_b"), image)
    if tree is None:
        tree = _new_group(FROST_GROUP, FROST_INPUTS, FROST_OUTPUTS)
        _build_frost(tree, image)
    return tree


def _inputs(g, gin):
    return {s.name: g.socket(s, "v" if s.type in ("RGBA", "VECTOR") else "f", 0) for s in gin.outputs if s.name}


def _sample(g, img, name, su, sv, depth):
    """Sample ``img`` at Source UV (su, sv) (v from the top): (rgb, alpha)."""
    tex = g.node("ShaderNodeTexImage", depth)
    tex.name = tex.label = name
    tex.image = img
    tex.extension = "REPEAT"
    tex.interpolation = "Linear"
    g.feed(tex.inputs[0], g.vec(su, 1.0 - sv, 0.0))
    return g.socket(tex.outputs["Color"], "v", depth + 1), g.socket(tex.outputs["Alpha"], "f", depth + 1)


def _tangent_normal(g, x, y, depth):
    """A tangent-space normal (x, y) of the game's frame (Normal Map node)."""
    nz = g.sqrt(g.max(1.0 - g.clamp(x * x + y * y), 0.0))
    inv = 1.0 / g.max(g.sqrt(x * x + y * y + nz * nz), 1e-6)
    nmap = g.node("ShaderNodeNormalMap", depth)
    nmap.space = "TANGENT"
    g.feed(nmap.inputs["Color"], g.vec(x * inv * 0.5 + 0.5, y * inv * 0.5 + 0.5, nz * inv * 0.5 + 0.5))
    return g.socket(nmap.outputs[0], "v", depth + 1)


def _build_rain(tree, image):
    nodes = tree.nodes
    gin = nodes.new("NodeGroupInput")
    g = Graph(tree, origin=(-2200.0, 0.0))
    inp = _inputs(g, gin)
    geo = g.node("ShaderNodeNewGeometry", 0)
    n_vertex = g.socket(geo.outputs["Normal"], "v", 0)
    px, _py, pz = g.sep(inp["Position"])
    x_in, z_in = px * (1.0 / INCH), pz * (1.0 / INCH)

    # droplet texture, Source UV (v from the top) tiled 2.5 x Tile
    u, v, _ = g.sep(inp["UV"])
    k = inp["Tile"] * 2.5
    rgb, mask = _sample(g, image, "droplets", u * k, (1.0 - v) * k, 2)
    r, gg, phase_t = g.sep(rgb)
    nx, ny = r * 2.0 - 1.0, gg * 2.0 - 1.0

    # wading: water between the feet (min = 0) and the water level
    wl = inp["Water"] * (1.0 / INCH)
    water = g.op("GREATER_THAN", wl, 0.0) * (1.0 - g.smoothstep(0.0, wl + 4.0, z_in) + wl * 0.02)
    W = g.clamp(water + inp["Wetness"]) * 1.1 * inp["Coverage"]
    W1 = g.clamp(W)
    t, speed = inp["Time"], inp["Speed"]
    phase = phase_t + x_in * 0.01
    cycle = g.fract(phase + t * 0.1 * speed * speed)
    _, _, nz = g.sep(n_vertex)
    drop = g.clamp((W * 0.25 - cycle) * 5.0 / (inp["Coverage"] + 0.001)) * g.clamp((nz + 0.75) * 4.0)

    rough_in = inp["Roughness"]
    rr = g.clamp((rough_in - 0.75) * 4.0)
    dark = g.clamp(drop * mask + W1 * 0.5) * (rr * 0.75 + 0.25) * W1
    dropf = drop * g.clamp(1.0 - rr)

    wet = [g.pow(g.max(c, 0.0), 1.6) * 0.6 for c in g.sep(inp["Color"])]
    color = g.mix(inp["Color"], g.vec(*wet), dark)
    shimmer = (g.op("COSINE", (phase + t * 0.2) * (2.0 * math.pi)) * 0.5 + 0.5) * W1 * 0.2
    rough = g.mix(rough_in, 0.1, inp["AO"] * g.clamp(dropf * mask * 4.0 + shimmer + W * 0.4))

    nzd = g.sqrt(g.max(1.0 - g.clamp(nx * nx + ny * ny), 0.0))
    nmap = g.node("ShaderNodeNormalMap", 8)
    nmap.space = "TANGENT"
    g.feed(nmap.inputs["Color"], g.vec(r, gg, nzd * 0.5 + 0.5))
    n_drop = g.socket(nmap.outputs[0], "v", 9)
    exaggerated = g.normalize(g.mix(n_vertex, inp["Normal"], dark * 1.5 + 1.0))
    normal = g.normalize(g.mix(exaggerated, n_drop, dropf))

    gout = nodes.new("NodeGroupOutput")
    gout.location = (g.origin[0] + 14 * g.COLUMN, 0)
    g.feed(gout.inputs["Color"], color)
    g.feed(gout.inputs["Roughness"], rough)
    g.feed(gout.inputs["Normal"], normal)
    gin.location = (g.origin[0] - 300, 0)


def _build_frost(tree, img):
    nodes = tree.nodes
    gin = nodes.new("NodeGroupInput")
    g = Graph(tree, origin=(-2600.0, 0.0))
    inp = _inputs(g, gin)
    geo = g.node("ShaderNodeNewGeometry", 0)
    n_vertex = g.socket(geo.outputs["Normal"], "v", 0)
    view = g.socket(geo.outputs["Incoming"], "v", 0)
    n_mapped = inp["Normal"]
    rough_in, metal, ao = inp["Roughness"], inp["Metallic"], inp["AO"]
    X = g.min(inp["Frost"], inp["Limit"])
    Y = inp["Limit"]
    Z = inp["Melt"] * X  # melt water needs frost to melt
    _, _, pz = g.sep(inp["Position"])

    u, v, _ = g.sep(inp["UV"])
    v = 1.0 - v  # Source UV
    S = inp["Scale"]
    a_rgb, _a_alpha = _sample(g, img, "frost_a", u * S * 0.125 + 0.37, v * S * 0.125 + 0.37, 2)
    n1 = a_rgb.z
    cs, sn = ROT
    pu, pv = u * S, v * S
    b_rgb, b_alpha = _sample(g, img, "frost_b", pu * cs - pv * sn, pu * sn + pv * cs, 2)
    bx, by, n2 = g.sep(b_rgb)
    cx, cy = bx * 2.0 - 1.0, by * 2.0 - 1.0
    dx, dy = cx * cs + cy * sn, cy * cs - cx * sn  # crystal normal, rotated back

    R = g.clamp((rough_in - 0.75) * 4.0)
    Rn = 1.0 - R
    P = g.clamp(n1 * 0.7 + (1.0 - metal) * 0.3)
    growing = g.op("LESS_THAN", X, Y)
    G1 = g.clamp((g.clamp(1.0 - X / g.max(Y, 1e-4)) - P * 0.6) * 2.5)
    F1 = Y * (1.0 - G1)
    M1 = (1.0 - g.clamp(((1.0 - g.clamp(Z / g.max(Y - X, 0.001))) - g.clamp(P + R * 0.4) * 0.6) * 2.5)) * (Y - F1)
    F = g.mix(X, F1, growing)
    Mw = g.mix(Z, M1, growing)
    K = g.clamp(G1 * 3.0) * growing
    E = g.clamp(1.0 - F / g.max(Y, 1e-4))
    Mf = g.clamp(Mw / g.max(Y - F, 0.001))

    D = g.clamp(g.sqrt(g.dot(n_mapped - n_vertex, n_mapped - n_vertex)))
    _, _, nvz = g.sep(n_vertex)
    ao16 = g.pow(g.max(ao, 0.0), 16.0)
    Qw = g.clamp(g.mix(1.0, D, 0.4) * ao16 * g.mix(1.0, g.clamp(nvz), 0.2) + 0.2)
    Q = g.mix(Qw, 1.0, 1.0 - g.smoothstep(0.0, FEET_FROST, pz * (1.0 / INCH)))  # character only
    U = ao * ao * (1.0 - D)
    H = g.mix(g.clamp(g.mix(Q, Q * n2, 0.6) + (n1 - 0.5) * 0.3),
              g.clamp(Q * g.mix(1.0, n1, 0.2) * g.mix(0.7, 1.0, U)), R) - 1.0
    a1 = H + F * 0.46
    a2 = H + Y * 0.46
    L7 = g.clamp(a1 * g.mix(8.0, 2.5, R))
    T = g.mix(L7, g.max(L7, g.clamp(a2 * 2.5)), R)
    B = g.clamp(a1 * 2.5)
    J = g.clamp(g.clamp(a2 * 4.0) - g.clamp(a1 * 4.0))
    V = g.mix(0.8, 1.0, metal) * 0.5 + inp["Detail"]
    Tv = T * V
    S5 = g.smoothstep(0.0, 0.1, E)
    C = g.max(J, Tv * K) * Mf * V * S5  # melting crystals: wet, glossy

    rough1 = g.mix(rough_in, 0.08, C * (1.0 - R * 0.6))
    w9 = g.clamp((n2 - 1.0 + Mf) * 6.0) * C * Rn * S5
    rough2 = g.mix(rough1, 0.05, w9)

    dlen = g.sqrt(dx * dx + dy * dy)
    fres = 0.75 + g.pow(1.0 - g.clamp(g.dot(n_mapped, view)), 3.0)
    frost = g.clamp(T * g.mix(g.mix(0.02, 0.0, R), 1.0, g.max(B * B, g.mix(g.clamp(dlen * 3.0), b_alpha, R)))
                    * g.mix(0.3, 2.7 * g.mix(0.5, 1.0, U), R) * fres
                    * g.mix(1.0, g.clamp(b_alpha * 0.5 + 0.5 - E), R) * V
                    * g.mix(1.0, 0.35, K * Rn))

    n_crystal = _tangent_normal(g, dx * 2.5, dy * 2.5, 6)
    n_wet = g.normalize(g.mix(g.normalize(g.mix(n_mapped, n_vertex, C * 0.5 * Rn)), n_crystal, w9))
    bump = g.node("ShaderNodeBump", 9)
    bump.inputs["Strength"].default_value = 1.0
    g.feed(bump.inputs["Height"], frost)
    g.feed(bump.inputs["Distance"], g.mix(0.01, 0.05, R) * INCH)
    g.feed(bump.inputs["Normal"], n_wet)
    n_bump = g.socket(bump.outputs[0], "v", 10)
    n_flake = _tangent_normal(g, dx, dy, 6)
    normal = g.normalize(g.mix(n_bump, n_flake, Tv * (1.0 - R * 0.9)))

    base = inp["Color"] * g.mix(1.0, g.mix(0.8, 0.55, R), C)
    color = g.mix(base, g.vec(*FROST_COLOR), frost)
    rough = g.mix(rough2, g.mix(0.4, 0.12, K), Tv * g.mix(0.5, 1.0, B))
    metallic = metal * (1.0 - frost)

    gout = nodes.new("NodeGroupOutput")
    gout.location = (g.origin[0] + 16 * g.COLUMN, 0)
    g.feed(gout.inputs["Color"], color)
    g.feed(gout.inputs["Roughness"], rough)
    g.feed(gout.inputs["Normal"], normal)
    g.feed(gout.inputs["Metallic"], metallic)
    gin.location = (g.origin[0] - 300, 0)


# ---------------------------------------------------------------------------
# Material
# ---------------------------------------------------------------------------

def _bsdf(tree):
    return next((n for n in tree.nodes if n.bl_idname == "ShaderNodeBsdfPrincipled"), None)


def has_effects(mat):
    return mat is not None and mat.node_tree is not None and NODE_FROST in mat.node_tree.nodes


def _ao_source(tree):
    """The glTF occlusion channel of the material (input of the glTF
    settings group), None without one."""
    for node in tree.nodes:
        if node.bl_idname == "ShaderNodeGroup" and not node.name.startswith(PREFIX):
            sock = node.inputs.get("Occlusion")
            if sock is not None and sock.is_linked:
                return sock.links[0].from_socket
    return None


def _aux(tree, kind, suffix, location, label=None):
    node = tree.nodes.new(kind)
    node.name = f"{PREFIX}_{suffix}"
    node.label = label or node.name
    node.location = location
    return node


def _attr(tree, links, name, attr_type, target, location):
    node = _aux(tree, "ShaderNodeAttribute", name, location)
    node.attribute_type = attr_type
    node.attribute_name = name
    links.new(node.outputs["Fac"], target)
    return node


def _clock(tree, location):
    """Value node: the current frame in seconds (driver)."""
    node = _aux(tree, "ShaderNodeValue", "clock", location, "Frame (seconds)")
    path = f'nodes["{node.name}"].outputs[0].default_value'
    fc = tree.driver_add(path)
    drv = fc.driver
    drv.type = "SCRIPTED"
    var = drv.variables.new()
    var.name = "fps"
    var.type = "CONTEXT_PROP"
    var.targets[0].context_property = "ACTIVE_SCENE"
    var.targets[0].data_path = "render.fps"
    drv.expression = "frame / max(fps, 1)"
    return node


def insert(mat, rain_image=None, frost_image=None):
    """Put the rain and frost groups between the material's inputs and its
    Principled BSDF (once). Returns True if the material has them."""
    if mat is None or mat.node_tree is None:
        return False
    if has_effects(mat):
        return True
    tree = mat.node_tree
    bsdf = _bsdf(tree)
    if bsdf is None:
        return False
    nodes, links = tree.nodes, tree.links
    x, y = bsdf.location.x, bsdf.location.y
    src = {name: (bsdf.inputs[name].links[0].from_socket if bsdf.inputs[name].is_linked else None)
           for name in BSDF}

    rain = _aux(tree, "ShaderNodeGroup", "rain", (x - 520, y + 260), "Special Shader: Rain")
    rain.node_tree = rain_group(rain_image)
    rain.width = 200
    frost = _aux(tree, "ShaderNodeGroup", "frost", (x - 260, y + 260), "Special Shader: Frost")
    frost.node_tree = frost_group(frost_image)
    frost.width = 200

    for name in ("Base Color", "Roughness", "Normal"):
        dst = rain.inputs[GROUP_SOCKET[name]]
        if src[name] is not None:
            links.new(src[name], dst)
        elif name != "Normal":
            dv = bsdf.inputs[name].default_value
            dst.default_value = tuple(dv) if name == "Base Color" else dv
    if src["Normal"] is None:
        geo = _aux(tree, "ShaderNodeNewGeometry", "geo", (x - 1040, y - 200))
        links.new(geo.outputs["Normal"], rain.inputs["Normal"])
    if src["Metallic"] is not None:
        links.new(src["Metallic"], frost.inputs["Metallic"])
    else:
        frost.inputs["Metallic"].default_value = bsdf.inputs["Metallic"].default_value
    for sock in ("Color", "Roughness", "Normal"):
        links.new(rain.outputs[sock], frost.inputs[sock])
    for name in BSDF:
        links.new(frost.outputs[GROUP_SOCKET[name]], bsdf.inputs[name])

    ao = _ao_source(tree)
    if ao is not None:
        links.new(ao, rain.inputs["AO"])
        links.new(ao, frost.inputs["AO"])
    uv = _aux(tree, "ShaderNodeUVMap", "uv", (x - 1040, y + 500))
    coords = _aux(tree, "ShaderNodeTexCoord", "coords", (x - 1040, y + 380))
    for node in (rain, frost):
        links.new(uv.outputs[0], node.inputs["UV"])
        links.new(coords.outputs["Object"], node.inputs["Position"])

    # per face: drop tiling and frost scale (a missing attribute reads 0)
    for i, (attr_name, group, sock, lo) in enumerate((
            (TILE_ATTRIBUTE, rain, "Tile", 1.0), (SCALE_ATTRIBUTE, frost, "Scale", 1.0 / 64.0))):
        mx = _aux(tree, "ShaderNodeMath", attr_name + "_max", (x - 800, y + 140 - 120 * i))
        mx.operation = "MAXIMUM"
        mx.inputs[1].default_value = lo
        _attr(tree, links, attr_name, "GEOMETRY", mx.inputs[0], (x - 1040, y + 140 - 120 * i))
        links.new(mx.outputs[0], group.inputs[sock])

    # per agent: strengths from object attributes
    row = y - 120
    for attr_name, group, sock in ((ATTR_WETNESS, rain, "Wetness"), (ATTR_WATER, rain, "Water"),
                                   (ATTR_SPEED, rain, "Speed"), (ATTR_FROST, frost, "Frost"),
                                   (ATTR_LIMIT, frost, "Limit"), (ATTR_MELT, frost, "Melt")):
        _attr(tree, links, attr_name, "OBJECT", group.inputs[sock], (x - 1040, row))
        row -= 110
    # Time = clock * animate + time offset
    clock = _clock(tree, (x - 1040, row))
    mul = _aux(tree, "ShaderNodeMath", "time", (x - 800, row))
    mul.operation = "MULTIPLY_ADD"
    links.new(clock.outputs[0], mul.inputs[0])
    _attr(tree, links, ATTR_ANIMATE, "OBJECT", mul.inputs[1], (x - 1040, row - 110))
    _attr(tree, links, ATTR_TIME, "OBJECT", mul.inputs[2], (x - 1040, row - 220))
    links.new(mul.outputs[0], rain.inputs["Time"])
    return True


def remove(mat):
    """Take both groups out again; the BSDF gets its inputs back. True if
    something was removed."""
    if not has_effects(mat):
        return False
    tree = mat.node_tree
    bsdf = _bsdf(tree)
    rain, frost = tree.nodes.get(NODE_RAIN), tree.nodes.get(NODE_FROST)
    links = tree.links
    for name in BSDF:
        holder = frost if name == "Metallic" or rain is None else rain
        sock = holder.inputs[GROUP_SOCKET[name]]
        src = sock.links[0].from_socket if sock.is_linked else None
        for link in list(bsdf.inputs[name].links):
            links.remove(link)
        if src is not None and not src.node.name.startswith(PREFIX):
            links.new(src, bsdf.inputs[name])
        elif name != "Normal":
            dv = sock.default_value
            bsdf.inputs[name].default_value = tuple(dv) if name == "Base Color" else dv
    if tree.animation_data is not None:
        for fc in list(tree.animation_data.drivers):
            if fc.data_path.startswith(f'nodes["{PREFIX}'):
                tree.animation_data.drivers.remove(fc)
    for node in [n for n in tree.nodes if n.name.startswith(PREFIX)]:
        tree.nodes.remove(node)
    return True


# ---------------------------------------------------------------------------
# Mesh
# ---------------------------------------------------------------------------

def _uv_area(uv, poly):
    pts = [uv.data[i].uv for i in poly.loop_indices]
    a = 0.0
    for i in range(len(pts)):
        p, q = pts[i], pts[(i + 1) % len(pts)]
        a += p.x * q.y - q.x * p.y
    return abs(a) * 0.5


def tile_factors(mesh):
    """Per face: 3 where the first UV map is coarse (UV area per square
    inch below TILE_THRESHOLD, the shader's screen-space test), else 1."""
    uv = mesh.uv_layers[0] if mesh.uv_layers else None
    out = []
    for poly in mesh.polygons:
        area_in = poly.area / (INCH * INCH)
        if uv is None or area_in <= 0.0:
            out.append(1.0)
        else:
            out.append(3.0 if _uv_area(uv, poly) / area_in < TILE_THRESHOLD else 1.0)
    return out


def frost_scales(mesh):
    """Per face: the frost texture scale S, the power of two closest to
    0.25 / (UV units per inch) (exp2(round(log2(..))) in the shader)."""
    uv = mesh.uv_layers[0] if mesh.uv_layers else None
    out = []
    for poly in mesh.polygons:
        area_in = poly.area / (INCH * INCH)
        a = _uv_area(uv, poly) if uv is not None and area_in > 0.0 else 0.0
        if a <= 0.0:
            out.append(4.0)
            continue
        d = math.sqrt(a / area_in)
        out.append(2.0 ** math.floor(math.log2(0.25 / max(d, 1e-6)) + 0.5))
    return out


def _ensure_face_attribute(mesh, name, values):
    attr = mesh.attributes.get(name)
    if attr is not None and attr.domain == "FACE" and attr.data_type == "FLOAT" \
            and len(attr.data) == len(mesh.polygons):
        return attr
    if attr is not None:
        mesh.attributes.remove(attr)
    attr = mesh.attributes.new(name, "FLOAT", "FACE")
    attr.data.foreach_set("value", values(mesh))
    return attr


def ensure_attributes(mesh):
    _ensure_face_attribute(mesh, TILE_ATTRIBUTE, tile_factors)
    _ensure_face_attribute(mesh, SCALE_ATTRIBUTE, frost_scales)


# ---------------------------------------------------------------------------
# Agent
# ---------------------------------------------------------------------------

def _meshes(root):
    from .. import utils
    # cs.weapon gloves have their own special shader (see _sync_gloves)
    return [o for o in utils.agent_parts(root) if o.type == "MESH" and WEAPON_SKIN not in o]


def _values(s, effect):
    """Object attribute values of an agent's settings."""
    rain, frost = effect == RAIN, effect == FROST
    return {
        ATTR_ACTIVE: 1.0 if effect != NONE else 0.0,
        ATTR_WETNESS: float(s.rain_wetness) if rain else 0.0,
        ATTR_WATER: float(s.rain_water) if rain else 0.0,
        ATTR_TIME: float(s.rain_time),
        ATTR_SPEED: float(s.rain_speed),
        ATTR_ANIMATE: 1.0 if s.rain_animate else 0.0,
        ATTR_FROST: float(s.frost_amount) if frost else 0.0,
        ATTR_LIMIT: 1.0 if frost else 0.0,
        ATTR_MELT: float(s.frost_melt) if frost else 0.0,
    }


def _in_use(mat):
    """Whether any object in the file uses ``mat`` with an active effect."""
    for obj in bpy.data.objects:
        if obj.type == "MESH" and obj.get(ATTR_ACTIVE, 0.0) > 0.0 \
                and any(m is mat for m in obj.data.materials):
            return True
    return False


def effect_of(root):
    """The effect the agent shows (NONE when its texture is missing)."""
    effect = root.cs_agent.special_shader
    return effect if available(effect) else NONE


def apply(root):
    """Apply the agent's special shader settings: object attributes on its
    parts, the groups in its materials while needed, and the same effect
    on gloves from cs.weapon (they use the character shader too)."""
    s = root.cs_agent
    effect = effect_of(root)
    values = _values(s, effect)
    meshes = _meshes(root)
    for obj in meshes:
        for key, value in values.items():
            obj[key] = value
        obj.update_tag()
    mats = []
    for obj in meshes:
        for m in obj.data.materials:
            if m is not None and m not in mats:
                mats.append(m)
    if effect != NONE:
        rain_img, frost_img = effect_image(RAIN), effect_image(FROST)
        for obj in meshes:
            ensure_attributes(obj.data)
        for m in mats:
            insert(m, rain_img, frost_img)
    else:
        for m in mats:
            if not _in_use(m):
                remove(m)
    _sync_gloves(root, effect)
    return effect


def _sync_gloves(root, effect):
    """Gloves from cs.weapon get its own special shader with the same values."""
    from .. import utils
    s = root.cs_agent
    for obj in utils.agent_parts(root):
        ws = getattr(obj, "cs_weapon", None)
        if WEAPON_SKIN not in obj or ws is None or not hasattr(ws, "special_shader"):
            continue
        try:
            if effect == RAIN:
                ws.rain_wetness = s.rain_wetness
                ws.rain_time = s.rain_time
                ws.rain_speed = s.rain_speed
                ws.rain_animate = s.rain_animate
            elif effect == FROST:
                ws.frost_amount = s.frost_amount
                ws.frost_melt = s.frost_melt
            if ws.special_shader != effect:
                ws.special_shader = effect
        except (AttributeError, TypeError):
            continue
