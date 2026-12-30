# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright (c) 2026 ed3n
"""Roughness control for agent materials.

The glTF importer drives Principled Roughness straight from the packed
texture (Separate Color, green channel), so the socket has no value field
and CS2 agents can look like glass. cs.agent puts a Map Range in between::

    Roughness source --> Map Range (to min = object attribute) --> Principled Roughness

Before that, the roughness adjustment of the CS2 material is applied
(``g_vRoughnessAdjustBrightnessContrast`` from ``extras.vmat``, the game
brightens the roughness of e.g. gloves and sleeves this way)::

    r = clamp((r - 0.5) * contrast + 0.5 + brightness)

The lower bound comes from the custom property ``cs_agent_roughness_min``
of the mesh object (Attribute node, type Object). Materials stay shared
between agents, but every agent sets its own value (``Object.cs_agent.roughness_min``
on the root, copied to its parts). Objects without the property read 0,
i.e. the texture as imported. The default is 0: since libraries are
exported with Source2Viewer 21.1+ (see library/catalog.py MIN_S2V) the
roughness of the export matches the game, the slider is an override.
"""

import bpy

ATTR = "cs_agent_roughness_min"
NODE_RANGE = "cs_agent_roughness"
NODE_ATTR = "cs_agent_roughness_attr"
NODE_ADJUST = "cs_agent_roughness_adjust"
DEFAULT_MIN = 0.0
VMAT_ADJUST = "g_vRoughnessAdjustBrightnessContrast"


def _principled(tree):
    return next((n for n in tree.nodes if n.type == "BSDF_PRINCIPLED"), None)


def vmat_of(mat):
    """CS2 material (glTF extras.vmat, a custom property after import) or None."""
    if mat is None or "vmat" not in mat:
        return None
    value = mat["vmat"]
    try:
        return value.to_dict()
    except AttributeError:
        return dict(value) if isinstance(value, dict) else None


def roughness_adjust(vmat):
    """(brightness, contrast) of the CS2 material, None if neutral."""
    try:
        vec = (vmat or {}).get("VectorParams", {}).get(VMAT_ADJUST)
        brightness, contrast = float(vec[0]), float(vec[1])
    except (AttributeError, TypeError, ValueError, IndexError):
        return None
    if abs(brightness) < 1e-4 and abs(contrast - 1.0) < 1e-4:
        return None
    return brightness, contrast


def adjust_value(r, brightness, contrast):
    """Python reference of the node math (for tests)."""
    return min(1.0, max(0.0, (r - 0.5) * contrast + 0.5 + brightness))


def has_control(mat):
    return mat is not None and mat.node_tree is not None and NODE_RANGE in mat.node_tree.nodes


def setup_material(mat):
    """Insert the roughness control into ``mat`` (idempotent). Returns True
    if the material has it afterwards."""
    if mat is None or mat.node_tree is None:
        return False
    if has_control(mat):
        return True
    tree = mat.node_tree
    bsdf = _principled(tree)
    if bsdf is None:
        return False
    sock = bsdf.inputs["Roughness"]
    x, y = bsdf.location.x - 260, bsdf.location.y - 260

    rng = tree.nodes.new("ShaderNodeMapRange")
    rng.name = NODE_RANGE
    rng.label = "cs.agent Roughness"
    rng.data_type = "FLOAT"
    rng.interpolation_type = "LINEAR"
    rng.clamp = True
    rng.location = (x, y)
    rng.inputs["From Min"].default_value = 0.0
    rng.inputs["From Max"].default_value = 1.0
    rng.inputs["To Max"].default_value = 1.0

    src = None
    if sock.is_linked:
        link = sock.links[0]
        src = link.from_socket
        tree.links.remove(link)
    adjust = roughness_adjust(vmat_of(mat))
    if adjust is not None:
        brightness, contrast = adjust
        node = tree.nodes.new("ShaderNodeMath")
        node.name = NODE_ADJUST
        node.label = "CS2 Roughness Adjust"
        node.operation = "MULTIPLY_ADD"
        node.use_clamp = True
        node.location = (x - 220, y + 120)
        # (r - 0.5) * c + 0.5 + b  ==  r * c + (0.5 - 0.5 * c + b)
        node.inputs[1].default_value = contrast
        node.inputs[2].default_value = 0.5 - 0.5 * contrast + brightness
        if src is not None:
            tree.links.new(src, node.inputs[0])
        else:
            node.inputs[0].default_value = sock.default_value
        src = node.outputs[0]
    if src is not None:
        tree.links.new(src, rng.inputs["Value"])
    else:
        rng.inputs["Value"].default_value = sock.default_value

    attr = tree.nodes.new("ShaderNodeAttribute")
    attr.name = NODE_ATTR
    attr.label = "cs.agent Roughness Min"
    attr.attribute_type = "OBJECT"
    attr.attribute_name = ATTR
    attr.location = (x - 220, y - 120)
    tree.links.new(attr.outputs["Fac"], rng.inputs["To Min"])
    tree.links.new(rng.outputs["Result"], sock)
    return True


def setup_objects(objs):
    """Roughness control in all materials of ``objs`` (shared materials are
    handled once)."""
    seen = set()
    for obj in objs:
        if obj.type != "MESH":
            continue
        for mat in obj.data.materials:
            if mat is not None and mat.name not in seen:
                seen.add(mat.name)
                setup_material(mat)


def apply(root):
    """Copy the agent's roughness minimum to its parts."""
    from .. import utils
    value = float(root.cs_agent.roughness_min)
    for obj in utils.agent_parts(root):
        obj[ATTR] = value
        obj.update_tag()
