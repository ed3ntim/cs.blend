# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright (c) 2026 ed3n
"""Where new agents go: 3D cursor or standing on a selected object.

Agents are exported facing -Y with the feet at z = 0 (the origin of the
armature), so placing is a matter of a location, an "up" direction and the
rotation around it. The alignment is stored on the root, the Active Agent
panel can then change scale and rotation without losing it.
"""

from mathutils import Matrix, Quaternion, Vector

from .. import utils

PROP_ALIGN = "cs_agent_align"  # on the root: quaternion of the surface alignment
UP = Vector((0.0, 0.0, 1.0))


def surface_target(context):
    """The mesh to stand on: the active object, else the first selected
    mesh. Agents are never targets."""
    cands = [context.active_object] + list(context.selected_objects)
    for obj in cands:
        if obj is not None and obj.type == "MESH" and utils.agent_root(obj) is None:
            return obj
    return None


def _world_bounds(obj):
    pts = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    return lo, hi


def top_point(context, target):
    """(location, normal) on top of ``target``: straight down onto it at the
    3D cursor if the cursor is above the object, else at its center."""
    lo, hi = _world_bounds(target)
    cursor = context.scene.cursor.location
    inside = lo.x <= cursor.x <= hi.x and lo.y <= cursor.y <= hi.y
    x, y = (cursor.x, cursor.y) if inside else ((lo.x + hi.x) / 2, (lo.y + hi.y) / 2)
    origin = Vector((x, y, hi.z + max(1.0, (hi.z - lo.z))))
    depsgraph = context.evaluated_depsgraph_get()
    evaluated = target.evaluated_get(depsgraph)
    inv = target.matrix_world.inverted()
    local_origin = inv @ origin
    local_dir = (inv.to_3x3() @ Vector((0.0, 0.0, -1.0))).normalized()
    hit, loc, normal, _index = evaluated.ray_cast(local_origin, local_dir)
    if hit:
        normal_world = (inv.transposed().to_3x3() @ normal).normalized()
        return target.matrix_world @ loc, normal_world
    return Vector((x, y, hi.z)), UP.copy()


def alignment(normal, align):
    """Quaternion turning +Z to the surface normal (identity if upright)."""
    if not align or normal is None or normal.length < 1e-6:
        return Quaternion()
    return UP.rotation_difference(normal.normalized())


def compose(location, align_quat, rotation, scale):
    return (Matrix.Translation(location) @ align_quat.to_matrix().to_4x4()
            @ Matrix.Rotation(rotation, 4, "Z") @ Matrix.Diagonal((scale, scale, scale, 1.0)))


def place(root, location, align_quat, rotation, scale, parent=None):
    """Put the agent root at ``location`` (world), store alignment and the
    panel values, optionally parent it (keeping the world transform)."""
    root[PROP_ALIGN] = list(align_quat)
    state = root.cs_agent
    state["scale"] = scale
    state["rotation"] = rotation
    world = compose(location, align_quat, rotation, scale)
    if parent is not None:
        root.parent = parent
        root.matrix_parent_inverse = parent.matrix_world.inverted()
    root.matrix_world = world


def stored_alignment(root):
    try:
        return Quaternion(root.get(PROP_ALIGN, (1.0, 0.0, 0.0, 0.0)))
    except (TypeError, ValueError):
        return Quaternion()
