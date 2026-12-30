# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright (c) 2026 ed3n
"""Patch slots in the body material.

CS2 draws patches in the shader of the body material, placed in the UV
space of the body texture (see library/patches.py). cs.agent rebuilds
that on top of the material the glTF importer created::

    UV Map --> [cs.agent Patch UV] --> Patch image / Backing image
                                              |
    Base Color source --> [cs.agent Patch Mix] x3 --> Principled Base Color
    Roughness source  --> Mix (embroidery is matte)  --> Principled Roughness

Two shared, versioned node groups hold the logic; the image nodes live in
the material so every agent keeps its own patches. Patch images use
"Clip" extension, so everything outside the patch is transparent.
Patches follow the mesh through any deformation (posing, animation)
because they are part of its material.
"""

import json
import os

import bpy

from .. import utils
from ..library import patches as P

GROUP_VERSION = 1
GROUP_UV = f"cs.agent Patch UV v{GROUP_VERSION}"
GROUP_MIX = f"cs.agent Patch Mix v{GROUP_VERSION}"
EMPTY_IMAGE = "cs.agent Empty Patch"
PATCH_ROUGHNESS = 0.9

PROP_SOURCE = "cs_agent_source"  # original glTF material name on patch materials


def _node_name(i, what):
    return f"cs_agent_patch{i}_{what}"


# ---------------------------------------------------------------------------
# Node groups
# ---------------------------------------------------------------------------

def _socket(tree, name, in_out, kind, default=None):
    sock = tree.interface.new_socket(name=name, in_out=in_out, socket_type=kind)
    if default is not None and hasattr(sock, "default_value"):
        sock.default_value = default
    return sock


def _vmath(tree, op, a=None, b=None, scale=None, loc=(0, 0)):
    node = tree.nodes.new("ShaderNodeVectorMath")
    node.operation = op
    node.location = loc
    if a is not None:
        tree.links.new(a, node.inputs[0])
    if b is not None:
        if isinstance(b, tuple):
            node.inputs[1].default_value = b
        else:
            tree.links.new(b, node.inputs[1])
    if scale is not None:
        tree.links.new(scale, node.inputs["Scale"])
    return node


def _math(tree, op, a, b, loc=(0, 0)):
    node = tree.nodes.new("ShaderNodeMath")
    node.operation = op
    node.location = loc
    for i, v in enumerate((a, b)):
        if isinstance(v, (int, float)):
            node.inputs[i].default_value = v
        else:
            tree.links.new(v, node.inputs[i])
    return node


def _build_uv_group():
    """Body UV -> patch / backing image UV (same math as patches.patch_coords)."""
    tree = bpy.data.node_groups.new(GROUP_UV, "ShaderNodeTree")
    _socket(tree, "UV", "INPUT", "NodeSocketVector")
    _socket(tree, "Center", "INPUT", "NodeSocketVector", (0.5, 0.5, 0.0))
    _socket(tree, "Scale", "INPUT", "NodeSocketFloat", 10.0)
    _socket(tree, "Rotation", "INPUT", "NodeSocketFloat", 0.0)
    _socket(tree, "Squash", "INPUT", "NodeSocketFloat", 1.0)
    _socket(tree, "Backing Scale", "INPUT", "NodeSocketFloat", 1.3)
    _socket(tree, "Patch Vector", "OUTPUT", "NodeSocketVector")
    _socket(tree, "Backing Vector", "OUTPUT", "NodeSocketVector")
    n_in = tree.nodes.new("NodeGroupInput")
    n_in.location = (-900, 0)
    n_out = tree.nodes.new("NodeGroupOutput")
    n_out.location = (700, 0)

    # Offset from the center in glTF orientation (v down): (du, -dv).
    d = _vmath(tree, "SUBTRACT", n_in.outputs["UV"], n_in.outputs["Center"], loc=(-700, 0))
    d_gl = _vmath(tree, "MULTIPLY", d.outputs[0], (1.0, -1.0, 0.0), loc=(-520, 0))
    rot = tree.nodes.new("ShaderNodeVectorRotate")
    rot.rotation_type = "Z_AXIS"
    rot.location = (-340, 0)
    rot.inputs["Center"].default_value = (0.0, 0.0, 0.0)
    tree.links.new(d_gl.outputs[0], rot.inputs["Vector"])
    tree.links.new(n_in.outputs["Rotation"], rot.inputs["Angle"])

    # Squash makes the patch wider along its x axis (1 / squash in image space).
    inv_squash = _math(tree, "DIVIDE", 1.0, n_in.outputs["Squash"], loc=(-520, -220))
    squash = tree.nodes.new("ShaderNodeCombineXYZ")
    squash.location = (-340, -220)
    tree.links.new(inv_squash.outputs[0], squash.inputs["X"])
    squash.inputs["Y"].default_value = 1.0
    squash.inputs["Z"].default_value = 1.0
    shaped = _vmath(tree, "MULTIPLY", rot.outputs[0], squash.outputs[0], loc=(-160, 0))

    bscale = _math(tree, "DIVIDE", n_in.outputs["Scale"], n_in.outputs["Backing Scale"], loc=(-160, -220))
    for row, (scale_socket, out_name) in enumerate(((n_in.outputs["Scale"], "Patch Vector"),
                                                     (bscale.outputs[0], "Backing Vector"))):
        y = -row * 260
        scaled = _vmath(tree, "SCALE", shaped.outputs[0], scale=scale_socket, loc=(40, y))
        # Back to image coordinates: (x + 0.5, 0.5 - y).
        flip = _vmath(tree, "MULTIPLY", scaled.outputs[0], (1.0, -1.0, 0.0), loc=(220, y))
        moved = _vmath(tree, "ADD", flip.outputs[0], (0.5, 0.5, 0.0), loc=(400, y))
        tree.links.new(moved.outputs[0], n_out.inputs[out_name])
    return tree


def _mix(tree, data_type, a, b, fac, loc):
    node = tree.nodes.new("ShaderNodeMix")
    node.data_type = data_type
    node.location = loc
    if data_type == "RGBA":
        sock_a, sock_b, out = node.inputs[6], node.inputs[7], node.outputs[2]
    else:
        sock_a, sock_b, out = node.inputs[2], node.inputs[3], node.outputs[0]
    for sock, v in ((sock_a, a), (sock_b, b)):
        if isinstance(v, (int, float)):
            sock.default_value = v
        else:
            tree.links.new(v, sock)
    tree.links.new(fac, node.inputs[0])
    return out


def _build_mix_group():
    """Lay backing and patch over the base color; output the coverage mask."""
    tree = bpy.data.node_groups.new(GROUP_MIX, "ShaderNodeTree")
    _socket(tree, "Color", "INPUT", "NodeSocketColor", (0.5, 0.5, 0.5, 1.0))
    _socket(tree, "Patch", "INPUT", "NodeSocketColor", (1.0, 1.0, 1.0, 1.0))
    _socket(tree, "Patch Alpha", "INPUT", "NodeSocketFloat", 0.0)
    _socket(tree, "Backing", "INPUT", "NodeSocketColor", (0.2, 0.2, 0.2, 1.0))
    _socket(tree, "Backing Alpha", "INPUT", "NodeSocketFloat", 0.0)
    _socket(tree, "Show", "INPUT", "NodeSocketFloat", 0.0)
    _socket(tree, "Show Backing", "INPUT", "NodeSocketFloat", 1.0)
    _socket(tree, "Color", "OUTPUT", "NodeSocketColor")
    _socket(tree, "Mask", "OUTPUT", "NodeSocketFloat")
    n_in = tree.nodes.new("NodeGroupInput")
    n_in.location = (-700, 0)
    n_out = tree.nodes.new("NodeGroupOutput")
    n_out.location = (500, 0)

    show_b = _math(tree, "MULTIPLY", n_in.outputs["Show"], n_in.outputs["Show Backing"], loc=(-500, -200))
    bf = _math(tree, "MULTIPLY", n_in.outputs["Backing Alpha"], show_b.outputs[0], loc=(-320, -200))
    pf = _math(tree, "MULTIPLY", n_in.outputs["Patch Alpha"], n_in.outputs["Show"], loc=(-320, -380))
    c1 = _mix(tree, "RGBA", n_in.outputs["Color"], n_in.outputs["Backing"], bf.outputs[0], (-120, 0))
    c2 = _mix(tree, "RGBA", c1, n_in.outputs["Patch"], pf.outputs[0], (120, 0))
    mask = _math(tree, "MAXIMUM", bf.outputs[0], pf.outputs[0], loc=(120, -300))
    tree.links.new(c2, n_out.inputs["Color"])
    tree.links.new(mask.outputs[0], n_out.inputs["Mask"])
    return tree


def ensure_groups():
    uv = bpy.data.node_groups.get(GROUP_UV) or _build_uv_group()
    mix = bpy.data.node_groups.get(GROUP_MIX) or _build_mix_group()
    return uv, mix


def empty_image():
    """1x1 transparent image for slots without a patch (a missing image
    would render pink in Cycles)."""
    img = bpy.data.images.get(EMPTY_IMAGE)
    if img is None:
        img = bpy.data.images.new(EMPTY_IMAGE, 1, 1, alpha=True)
        img.pixels[:] = (0.0, 0.0, 0.0, 0.0)
        img.use_fake_user = True
    return img


def load_image(path):
    """Image data block for a file (shared between materials) or None."""
    if not path:
        return None
    path = bpy.path.abspath(path)
    if not os.path.isfile(path):
        return None
    try:
        img = bpy.data.images.load(path, check_existing=True)
    except RuntimeError:
        return None
    img.alpha_mode = "STRAIGHT"
    return img


# ---------------------------------------------------------------------------
# Materials
# ---------------------------------------------------------------------------

def _principled(tree):
    return next((n for n in tree.nodes if n.type == "BSDF_PRINCIPLED"), None)


def _source_socket(tree, sock, default_node_type, loc):
    """Socket feeding ``sock``; if nothing does, a value node holding its
    default (so the chain can be inserted)."""
    if sock.is_linked:
        link = sock.links[0]
        src = link.from_socket
        tree.links.remove(link)
        return src
    node = tree.nodes.new(default_node_type)
    node.location = loc
    node.outputs[0].default_value = sock.default_value
    return node.outputs[0]


def is_patch_material(mat):
    return mat is not None and utils.PROP_SLOTS in mat


def material_slots(mat):
    """PatchSlot list stored on a patch material."""
    try:
        return [P.PatchSlot.from_dict(d) for d in json.loads(mat[utils.PROP_SLOTS])]
    except (KeyError, TypeError, ValueError):
        return []


def setup_material(mat, slots, uv_map, backing_lookup):
    """Insert the patch chain into ``mat`` (a copy owned by one agent).
    ``backing_lookup(vtex)`` resolves backing textures to files.
    Returns warnings."""
    tree = mat.node_tree
    bsdf = _principled(tree) if tree else None
    if bsdf is None:
        return [f"{mat.name}: no Principled BSDF, patches unavailable"]
    uv_group, mix_group = ensure_groups()
    x0, y0 = bsdf.location.x - 1500, bsdf.location.y + 600

    uv = tree.nodes.new("ShaderNodeUVMap")
    uv.name = "cs_agent_patch_uv"
    uv.uv_map = uv_map
    uv.location = (x0 - 300, y0)

    color = _source_socket(tree, bsdf.inputs["Base Color"], "ShaderNodeRGB", (x0, y0 + 300))
    rough = _source_socket(tree, bsdf.inputs["Roughness"], "ShaderNodeValue", (x0, y0 + 150))
    blank = empty_image()
    for row, slot in enumerate(slots):
        i = slot.index
        y = y0 - row * 520
        g = tree.nodes.new("ShaderNodeGroup")
        g.node_tree = uv_group
        g.name = _node_name(i, "uv")
        g.label = f"Patch {i + 1} UV"
        g.location = (x0, y)
        tree.links.new(uv.outputs["UV"], g.inputs["UV"])
        g.inputs["Squash"].default_value = slot.squash
        g.inputs["Backing Scale"].default_value = max(slot.backing_scale, 1e-3)

        images = {}
        for k, (what, path) in enumerate((("img", ""), ("backing", backing_lookup(slot.backing)))):
            node = tree.nodes.new("ShaderNodeTexImage")
            node.name = _node_name(i, what)
            node.label = f"Patch {i + 1} " + ("Image" if what == "img" else "Backing")
            node.extension = "CLIP"
            node.location = (x0 + 250, y - k * 260)
            node.image = load_image(path) or blank
            tree.links.new(g.outputs["Patch Vector" if what == "img" else "Backing Vector"], node.inputs[0])
            images[what] = node

        m = tree.nodes.new("ShaderNodeGroup")
        m.node_tree = mix_group
        m.name = _node_name(i, "mix")
        m.label = f"Patch {i + 1}"
        m.location = (x0 + 600, y)
        tree.links.new(color, m.inputs["Color"])
        tree.links.new(images["img"].outputs["Color"], m.inputs["Patch"])
        tree.links.new(images["img"].outputs["Alpha"], m.inputs["Patch Alpha"])
        tree.links.new(images["backing"].outputs["Color"], m.inputs["Backing"])
        tree.links.new(images["backing"].outputs["Alpha"], m.inputs["Backing Alpha"])
        m.inputs["Show"].default_value = 0.0
        if slot.backing_scale <= 0:
            m.inputs["Show Backing"].default_value = 0.0
        color = m.outputs["Color"]

        r = tree.nodes.new("ShaderNodeMix")
        r.data_type = "FLOAT"
        r.name = _node_name(i, "rough")
        r.location = (x0 + 850, y - 200)
        tree.links.new(rough, r.inputs[2])
        r.inputs[3].default_value = PATCH_ROUGHNESS
        tree.links.new(m.outputs["Mask"], r.inputs[0])
        rough = r.outputs[0]

    tree.links.new(color, bsdf.inputs["Base Color"])
    tree.links.new(rough, bsdf.inputs["Roughness"])
    mat[utils.PROP_SLOTS] = json.dumps([s.to_dict() for s in slots])
    return []


def _find_material(root, slot_item):
    for obj in utils.agent_parts(root):
        for mat in obj.data.materials:
            if is_patch_material(mat) and mat.get(PROP_SOURCE) == slot_item.material \
                    and _node_name(slot_item.index, "mix") in mat.node_tree.nodes:
                return mat
    return None


def apply_slot(root, item):
    """Write one slot's settings (Object.cs_agent.patches[i]) into its
    material. Returns False if the material is gone."""
    mat = _find_material(root, item)
    if mat is None:
        return False
    slot = next((s for s in material_slots(mat) if s.index == item.index), None)
    if slot is None:
        return False
    nodes = mat.node_tree.nodes
    i = item.index
    cu, cv = slot.center
    g = nodes[_node_name(i, "uv")]
    g.inputs["Center"].default_value = (cu + item.offset[0], cv + item.offset[1], 0.0)
    g.inputs["Scale"].default_value = slot.scale / max(item.size, 1e-3)
    g.inputs["Rotation"].default_value = slot.rotation + item.rotation
    img = load_image(item.image_path)
    nodes[_node_name(i, "img")].image = img or empty_image()
    m = nodes[_node_name(i, "mix")]
    m.inputs["Show"].default_value = 1.0 if (item.enabled and img is not None) else 0.0
    m.inputs["Show Backing"].default_value = 1.0 if (item.show_backing and slot.backing_scale > 0) else 0.0
    return True


def apply_all(root):
    for item in root.cs_agent.patches:
        apply_slot(root, item)
