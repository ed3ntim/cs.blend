# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright (c) 2026 ed3n
"""Patch slots of CS2 agents, pure Python.

Patchable agents have a body material (shader ``csgo_character.vfx``) with
``F_PATCHES = 1`` and three patch slots. Each slot is placed in the UV
space of the body texture (TEXCOORD_0) by the material::

    g_bEnablePatch<N>          slot shown (0 in the model, the game enables
                               it when a patch is applied)
    g_vPatch<N>Offset          center of the patch = 0.5 + offset (glTF UV,
                               v pointing down)
    g_flPatch<N>Scale          patch size = 1 / scale (in UV units)
    g_flPatch<N>Rotation       rotation in radians
    g_flPatch<N>Squash         aspect correction: the patch is squash times
                               wider in UV (compensates stretched UV islands)
    g_flPatch<N>BackingScale   backing size = patch size * backing scale
    g_tPatch<N> / g_tPatch<N>Backing   patch texture / fabric backing

Checked against real exports (SAS, Phoenix): slot 1 of the SAS lands on
the Union Jack of the sleeve texture with the size of that flag, patches
render upright and unmirrored, and the Phoenix sleeve slot (squash 1.34)
is round only with the squash applied as above.
``patch_coords`` is the reference implementation of the mapping; the node
group in nodes/patch_nodes.py computes the same thing per shading point.
"""

import math
from dataclasses import dataclass

SLOT_COUNT = 3
SHADER_CHARACTER = "csgo_character.vfx"


@dataclass
class PatchSlot:
    index: int
    material: str = ""          # glTF material name of the body material
    enabled: bool = False       # enabled in the model's material
    offset: tuple = (0.0, 0.0)  # g_vPatch<N>Offset (x, y)
    scale: float = 1.0
    rotation: float = 0.0
    squash: float = 1.0
    backing_scale: float = 1.0
    texture: str = ""           # compiled texture (vtex) of the default patch
    backing: str = ""           # compiled texture (vtex) of the backing

    @property
    def label(self):
        return f"Patch {self.index + 1}"

    @property
    def center(self):
        """Center in Blender UV (v up)."""
        return 0.5 + self.offset[0], 0.5 - self.offset[1]

    @property
    def is_used(self):
        """Slots with scale 0 are unused (patch materials of the game)."""
        return self.scale > 1e-6

    def to_dict(self):
        return {"index": self.index, "material": self.material, "enabled": self.enabled,
                "offset": list(self.offset), "scale": self.scale, "rotation": self.rotation,
                "squash": self.squash, "backing_scale": self.backing_scale,
                "texture": self.texture, "backing": self.backing}

    @classmethod
    def from_dict(cls, data):
        off = list(data.get("offset") or (0.0, 0.0)) + [0.0, 0.0]
        return cls(index=int(data.get("index", 0)), material=data.get("material", ""),
                   enabled=bool(data.get("enabled", False)), offset=(float(off[0]), float(off[1])),
                   scale=float(data.get("scale", 1.0)), rotation=float(data.get("rotation", 0.0)),
                   squash=float(data.get("squash", 1.0)),
                   backing_scale=float(data.get("backing_scale", 1.0)),
                   texture=data.get("texture", ""), backing=data.get("backing", ""))


def _num(params, key, default):
    value = params.get(key, default)
    if isinstance(value, (list, tuple)):
        value = value[0] if value else default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _vec2(params, key):
    value = params.get(key) or (0.0, 0.0)
    if not isinstance(value, (list, tuple)):
        return 0.0, 0.0
    value = list(value) + [0.0, 0.0]
    try:
        return float(value[0]), float(value[1])
    except (TypeError, ValueError):
        return 0.0, 0.0


def _merged_params(vmat):
    params = {}
    for key in ("IntParams", "FloatParams", "VectorParams"):
        params.update(vmat.get(key) or {})
    return params


def has_patches(vmat):
    """True for a material with patch slots."""
    if not isinstance(vmat, dict):
        return False
    return int(_num(_merged_params(vmat), "F_PATCHES", 0)) == 1


def slots_from_vmat(vmat, material_name=""):
    """Patch slots of a material from Source2Viewer's ``extras.vmat``
    ([] if the material has none). Unused slots (scale 0) are left out."""
    if not has_patches(vmat):
        return []
    params = _merged_params(vmat)
    textures = vmat.get("TextureParams") or {}
    slots = []
    for i in range(SLOT_COUNT):
        slot = PatchSlot(
            index=i,
            material=material_name,
            enabled=bool(int(_num(params, f"g_bEnablePatch{i}", 0))),
            offset=_vec2(params, f"g_vPatch{i}Offset"),
            scale=_num(params, f"g_flPatch{i}Scale", 0.0),
            rotation=_num(params, f"g_flPatch{i}Rotation", 0.0),
            squash=_num(params, f"g_flPatch{i}Squash", 1.0) or 1.0,
            backing_scale=_num(params, f"g_flPatch{i}BackingScale", 1.0),
            texture=textures.get(f"g_tPatch{i}", ""),
            backing=textures.get(f"g_tPatch{i}Backing", ""),
        )
        if slot.is_used:
            slots.append(slot)
    return slots


def slots_from_gltf(data):
    """All patch slots of a model (glTF JSON), usually from one material."""
    from . import gltf
    out = []
    for name, vmat in gltf.material_extras(data):
        out += slots_from_vmat(vmat, name)
    return out


def patch_coords(u, v, slot, scale_mul=1.0, rotation_add=0.0, nudge=(0.0, 0.0), backing=False):
    """Map a body UV (Blender convention, v up) to the patch image UV
    (Blender convention). Inside the patch when both are in [0, 1].

    ``scale_mul`` / ``rotation_add`` / ``nudge`` are the user adjustments of
    the Active Agent panel (size factor, extra rotation, center offset in
    UV units). For the backing the patch is enlarged by its backing scale.
    """
    cu, cv = slot.center
    cu += nudge[0]
    cv += nudge[1]
    # Body UV in glTF orientation relative to the patch center.
    dx, dy = u - cu, (1.0 - v) - (1.0 - cv)
    size_scale = slot.scale / max(scale_mul, 1e-6)
    if backing:
        size_scale /= max(slot.backing_scale, 1e-6)
    a = slot.rotation + rotation_add
    ca, sa = math.cos(a), math.sin(a)
    x = (ca * dx - sa * dy) * size_scale
    y = (sa * dx + ca * dy) * size_scale
    x /= max(slot.squash, 1e-6)
    # Back to image coordinates (glTF y down -> Blender v up).
    return x + 0.5, 1.0 - (y + 0.5)
