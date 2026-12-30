# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright (c) 2026 ed3n
"""Glove skins from cs.weapon on an agent.

cs.weapon spawns gloves with ``rigged=True`` as a glove mesh (both hands,
vertex groups named like the CS2 arm bones) under its own armature. The
glove skeleton is the arm skeleton of the agents: in the rest pose every
arm, hand and finger bone sits where the agent's bone sits (checked on all
79 CS2 agent models, at most 0.1 mm apart). So the glove only has to move
from the glove armature to the agent's armature at the same rest-space
transform and get its Armature modifier pointed at the agent; it then
follows every pose and animation of the agent.

The glove object stays a cs.weapon object (skin, pattern and float are
edited in cs.weapon's panel or here). Its own armature object is removed.

Fingerless gloves (Hand Wraps, Bloodhound, Broken Fang, Hydra) model the
bare fingers in the skin material ``bare_arm_*``, which cs.weapon cuts off
with the arm. Those faces (hand and finger bones only, the forearm stays
under the sleeve) come from the glove's rig glb as a second object, the
fingers, with the agent's own skin material (its first-person bare arm,
kept by the template: utils.PROP_SKIN).
"""

import json
import os
import sys
import time

import bpy
from mathutils import Matrix

from .. import utils
from ..library import gltf, registry

# Hand bones that have to match between glove and agent.
HAND_BONES = ("hand_L", "hand_R")
# Rest positions further apart than this (metres) are reported.
MAX_OFFSET = 0.005


# ---------------------------------------------------------------------------
# cs.weapon
# ---------------------------------------------------------------------------

def weapon_api():
    """cs.weapon's public API (legacy add-on, extension or cs.blend module),
    or None when cs.weapon is not installed and enabled."""
    if not hasattr(bpy.types.Object, "cs_weapon"):  # registered only while enabled
        return None
    for key, mod in list(sys.modules.items()):
        if key != "cs_weapon" and not key.endswith(".cs_weapon"):
            continue
        api = getattr(mod, "api", None)
        if api is not None and getattr(api, "API_VERSION", 0) >= 1 and hasattr(api, "gloves"):
            return api
    return None


# The panel asks on every redraw: keep the list for a moment.
_CACHE_SECONDS = 2.0
_cache = {"time": -1e9, "api": None, "skins": [], "without_rig": 0}


def _scan(api):
    if _cache["api"] is api and time.monotonic() - _cache["time"] < _CACHE_SECONDS:
        return _cache
    skins, without_rig = [], 0
    for skin_id, name in api.skins(weapon_type="gloves"):
        info = api.skin_info(skin_id) or {}
        if info.get("glove") and info.get("rig"):
            skins.append((skin_id, name))
        else:
            without_rig += 1
    _cache.update(time=time.monotonic(), api=api, skins=skins, without_rig=without_rig)
    return _cache


def invalidate():
    _cache["time"] = -1e9


def _types(api, skins):
    """{skin id: glove type name} ("Hand Wraps", "Sport Gloves" ...)."""
    out = {}
    for skin_id, name in skins:
        info = api.skin_info(skin_id) or {}
        out[skin_id] = info.get("weapon_name") or name.split(" | ")[0]
    return out


def sync_glove_items(state):
    """Mirror the glove skins (filtered by search and type) into the
    picker list, keeping the selection where possible."""
    from .. import properties
    api = weapon_api()
    skins = glove_skins(api) if api is not None else []
    types = _types(api, skins) if api is not None else {}
    properties.set_glove_type_items(sorted(set(types.values()), key=str.lower))
    if state.get("glove_type", 0) >= len(properties._glove_type_items):
        state["glove_type"] = 0
    selected = selected_glove(state)
    words = state.glove_search.lower().split()
    kind = "" if state.glove_type == "ALL" else state.glove_type
    state.glove_items.clear()
    for skin_id, name in sorted(skins, key=lambda s: s[1].lower()):
        if kind and types.get(skin_id) != kind:
            continue
        if not all(w in name.lower() for w in words):
            continue
        item = state.glove_items.add()
        item.name, item.skin_id, item.glove_type = name, skin_id, types.get(skin_id, "")
    index = next((i for i, it in enumerate(state.glove_items) if it.skin_id == selected), 0)
    state["glove_index"] = index
    _cache["synced"] = (api, len(skins))


def selected_glove(state):
    if 0 <= state.glove_index < len(state.glove_items):
        return state.glove_items[state.glove_index].skin_id
    return ""


def needs_sync(state):
    """True when cs.weapon's glove list changed since the last sync (the
    panel then schedules sync_glove_items; drawing may not write)."""
    api = weapon_api()
    if api is None:
        return bool(state.glove_items)
    return _cache.get("synced") != (api, len(glove_skins(api)))


def schedule_sync():
    def run():
        try:
            sync_glove_items(bpy.context.window_manager.cs_agent)
        except Exception as exc:  # never let a timer raise
            utils.log.warning("cs.agent: glove list failed: %s", exc)
        return None
    if not bpy.app.timers.is_registered(run):
        bpy.app.timers.register(run, first_interval=0.0)


def glove_skins(api=None):
    """[(skin id, name)] of the glove skins cs.weapon can spawn with a
    skeleton (its library needs the rig export)."""
    api = api or weapon_api()
    return list(_scan(api)["skins"]) if api is not None else []


def glove_count_without_rig(api=None):
    """Number of glove skins in the cs.weapon library without a skeleton."""
    api = api or weapon_api()
    return _scan(api)["without_rig"] if api is not None else 0


# ---------------------------------------------------------------------------
# Gloves on an agent
# ---------------------------------------------------------------------------

def custom_gloves(root):
    """Glove objects from cs.weapon on this agent."""
    return [o for o in utils.agent_parts(root, gltf.ROLE_GLOVES) if utils.PROP_GLOVE in o]


def finger_parts(root):
    """Bare fingers added for fingerless gloves."""
    return [o for o in utils.agent_parts(root, gltf.ROLE_GLOVES) if o.get(utils.PROP_GLOVE_HANDS)]


def preview_icon(skin_id, api=None):
    """icon_id of a glove skin's inventory image (0 if there is none)."""
    api = api or weapon_api()
    info = api.skin_info(skin_id) if api is not None else None
    return registry.preview_file("glove:" + skin_id, (info or {}).get("icon", ""))


def is_stale(glove):
    """True when cs.weapon swapped the glove's mesh (other glove model
    chosen there): the new mesh has no fitting, apply the gloves again."""
    return glove.data is None or glove.data.name != glove.get(utils.PROP_GLOVE_MESH, "")


def _hand_extras(root, glove_arm):
    """Glove bones the agent lacks that hang below one of its hand bones
    (Moto Gloves: attachHand_L / attachHand_R, weighted, children of
    hand_L / hand_R). They can be added to the agent. Parents first."""
    agent_bones = root.data.bones
    extras = []
    for bone in glove_arm.data.bones:
        if bone.name in agent_bones:
            continue
        hand = next((p for p in bone.parent_recursive if p.name in HAND_BONES), None)
        if hand is not None and hand.name in agent_bones:
            extras.append(bone)
    extras.sort(key=lambda b: len(b.parent_recursive))
    return extras


def _check_bones(root, glove_arm):
    """Raise for gloves whose bones the agent lacks (except extra bones
    below a hand, see _hand_extras); return warnings for hands whose rest
    position differs."""
    agent_bones = root.data.bones
    extras = {b.name for b in _hand_extras(root, glove_arm)}
    missing = [b.name for b in glove_arm.data.bones if b.name not in agent_bones and b.name not in extras]
    if missing:
        raise RuntimeError(f"Agent has no bone {missing[0]} (and {len(missing) - 1} more) for these gloves"
                           if len(missing) > 1 else f"Agent has no bone {missing[0]} for these gloves")
    warnings = []
    for name in HAND_BONES:
        gb = glove_arm.data.bones.get(name)
        if gb is None:
            continue
        offset = (gb.head_local - agent_bones[name].head_local).length
        if offset > MAX_OFFSET:
            warnings.append(f"{name} of the gloves is {offset * 1000:.0f} mm off the agent's hand")
    return warnings


def _remove_object(obj):
    mats = [s.material for s in obj.material_slots if s.material is not None]
    bpy.data.objects.remove(obj, do_unlink=True)
    for mat in mats:
        if mat.users == 0:
            bpy.data.materials.remove(mat)


def _remove_worn(root):
    for obj in custom_gloves(root) + finger_parts(root):
        _remove_object(obj)


def remove_gloves(root):
    """Remove the cs.weapon gloves of an agent and show its own again."""
    _remove_worn(root)
    root.cs_agent.show_gloves = True


# ---------------------------------------------------------------------------
# Bare fingers of fingerless gloves
# ---------------------------------------------------------------------------

SKIN_PREFIX = "bare_arm"
GROUPS_KEY = "cs_agent_groups"  # on finger meshes: vertex group names in index order


def _base(name):
    head, _, tail = name.rpartition(".")
    return head if head and tail.isdigit() and len(tail) == 3 else name


def _keeps(bone):
    """Skin weighted to these bones is visible; the arm is under the sleeve."""
    return bone.startswith(("hand_", "finger_"))


def _finger_mesh_from(obj, rest):
    """Mesh of the skin faces on hand and finger bones of a glove view
    model object, transformed to rest space. None if there are none."""
    import bmesh
    names = [g.name for g in obj.vertex_groups]
    skin = {i for i, m in enumerate(obj.data.materials)
            if m is not None and _base(m.name).startswith(SKIN_PREFIX)}
    if not skin:
        return None
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    deform = bm.verts.layers.deform.verify()
    keep_vert = {}
    for v in bm.verts:
        best = max(v[deform].items(), key=lambda kv: kv[1], default=None)
        keep_vert[v.index] = best is not None and _keeps(names[best[0]])
    drop = [f for f in bm.faces if f.material_index not in skin
            or sum(keep_vert[v.index] for v in f.verts) * 2 < len(f.verts)]
    bmesh.ops.delete(bm, geom=drop, context="FACES")
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context="VERTS")
    if not bm.faces:
        bm.free()
        return None
    bm.transform(rest)
    order = {old: new for new, old in enumerate(sorted(skin))}
    for f in bm.faces:
        f.material_index = order[f.material_index]
    me = bpy.data.meshes.new("cs.agent fingers")
    for old in sorted(skin):
        me.materials.append(obj.data.materials[old])
    bm.to_mesh(me)
    bm.free()
    me[GROUPS_KEY] = json.dumps(names)
    return me


def finger_mesh(rig_path):
    """Cached finger mesh of a glove rig glb (imported once). None when the
    gloves cover the fingers."""
    key = os.path.normcase(os.path.abspath(rig_path))
    for me in bpy.data.meshes:
        if me.get(utils.PROP_HANDS_KEY) == key:
            return me if me.polygons else None
    kinds = ("objects", "meshes", "materials", "images", "armatures", "actions", "collections")
    before = {k: set(getattr(bpy.data, k)) for k in kinds}
    result = bpy.ops.import_scene.gltf(filepath=rig_path)
    new = {k: [d for d in getattr(bpy.data, k) if d not in before[k]] for k in kinds}
    me = None
    try:
        if "FINISHED" in result:
            bpy.context.view_layer.update()
            meshes = [o for o in new["objects"] if o.type == "MESH" and o.vertex_groups]
            view = next((o for o in meshes if o.name.endswith("viewmodel")), meshes[0] if meshes else None)
            if view is not None:
                arm = view.parent if view.parent is not None and view.parent.type == "ARMATURE" else None
                rest = (arm.matrix_world.inverted_safe() if arm else Matrix.Identity(4)) @ view.matrix_world
                me = _finger_mesh_from(view, rest)
                if me is not None:
                    me.name = "cs.agent fingers | " + os.path.splitext(os.path.basename(rig_path))[0]
    finally:
        keep_mats = {m for m in (me.materials if me else []) if m is not None}
        keep_imgs = {n.image for m in keep_mats if m.node_tree for n in m.node_tree.nodes
                     if n.type == "TEX_IMAGE" and n.image is not None}
        for obj in new["objects"]:
            bpy.data.objects.remove(obj, do_unlink=True)
        for kind, keep in (("meshes", {me}), ("armatures", set()), ("actions", set()),
                           ("materials", keep_mats), ("images", keep_imgs), ("collections", set())):
            coll = getattr(bpy.data, kind)
            for data in new[kind]:
                if data not in keep:
                    coll.remove(data)
    if me is None:  # remember "no bare fingers" as well
        me = bpy.data.meshes.new("cs.agent fingers | none")
        me[GROUPS_KEY] = "[]"
    me[utils.PROP_HANDS_KEY] = key
    return me if me.polygons else None


def add_fingers(root, rig_path):
    """Bare fingers for fingerless gloves on the agent (None for gloves
    that cover the fingers)."""
    me = finger_mesh(rig_path) if rig_path and os.path.isfile(rig_path) else None
    if me is None:
        return None
    obj = bpy.data.objects.new(f"{root.name} | Fingers", me)
    for coll in root.users_collection:
        coll.objects.link(obj)
    for name in json.loads(me.get(GROUPS_KEY, "[]")):
        obj.vertex_groups.new(name=name)
    obj.parent = root
    obj.matrix_parent_inverse = Matrix.Identity(4)
    mod = obj.modifiers.new("Armature", "ARMATURE")
    mod.object = root
    skin = root.get(utils.PROP_SKIN)
    if isinstance(skin, bpy.types.Material):
        for slot in obj.material_slots:
            slot.link = "OBJECT"
            slot.material = skin
    obj[utils.PROP_PART] = gltf.ROLE_GLOVES
    obj[utils.PROP_DEFAULT_GLOVES] = False
    obj[utils.PROP_GLOVE_HANDS] = True
    return obj


def add_hand_bones(context, root, glove_arm):
    """Add the glove's extra hand bones (_hand_extras) to the agent's
    armature, at their rest transform in the glove rig (glove and agent
    share the rest space of the arm bones). They have no animation of their
    own and follow the hand. Returns the names of the added bones."""
    extras = _hand_extras(root, glove_arm)
    if not extras:
        return []
    names = [b.name for b in extras]
    rest = [(b.name, b.parent.name, b.head_local.copy(), b.tail_local.copy(), b.matrix_local.copy(),
             b.use_deform) for b in extras]
    layer = context.view_layer
    active, hidden = layer.objects.active, root.hide_get()
    root.hide_set(False)
    layer.objects.active = root  # mode_set works on the view layer's active object
    try:
        bpy.ops.object.mode_set(mode="EDIT")
        try:
            edit = root.data.edit_bones
            for name, parent, head, tail, matrix, deform in rest:
                eb = edit.new(name)
                eb.head, eb.tail = head, tail
                eb.matrix = matrix
                eb.parent = edit[parent]
                eb.use_connect = False
                eb.use_deform = deform
        finally:
            bpy.ops.object.mode_set(mode="OBJECT")
    finally:
        layer.objects.active = active
        root.hide_set(hidden)
    return names


def bind_to_agent(root, glove, glove_arm):
    """Move a rigged glove from its armature to the agent's: same transform
    in rest space, Armature modifier on the agent. Removes the glove
    armature object (its data belongs to cs.weapon's templates)."""
    if glove.parent is glove_arm and glove.parent_type == "OBJECT":
        # From the local transform: matrix_world is not updated yet right
        # after the spawn.
        rest = glove.matrix_parent_inverse @ glove.matrix_basis
    else:
        bpy.context.view_layer.update()
        rest = glove_arm.matrix_world.inverted_safe() @ glove.matrix_world
    glove.parent = root
    glove.parent_type = "OBJECT"
    glove.matrix_parent_inverse = Matrix.Identity(4)
    glove.matrix_basis = rest
    mod = next((m for m in glove.modifiers if m.type == "ARMATURE"), None)
    if mod is None:
        mod = glove.modifiers.new("Armature", "ARMATURE")
    mod.object = root
    mod.use_vertex_groups = True
    # cs.weapon's rigid-part constraints point at the glove armature.
    for con in list(glove.constraints):
        if con.type == "ARMATURE":
            glove.constraints.remove(con)
    old_colls = list(glove.users_collection)
    for coll in old_colls:
        coll.objects.unlink(glove)
    for coll in root.users_collection:
        coll.objects.link(glove)
    # cs.weapon's per-scene collection was made for this glove only: drop it
    # when it is empty now (cs.weapon makes a new one on its next spawn).
    for coll in old_colls:
        if coll.get("cs_weapon_collection") and not coll.objects and not coll.children:
            bpy.data.collections.remove(coll)
    bpy.data.objects.remove(glove_arm, do_unlink=True)
    glove[utils.PROP_PART] = gltf.ROLE_GLOVES
    glove[utils.PROP_DEFAULT_GLOVES] = False
    glove[utils.PROP_GLOVE_MESH] = glove.data.name


def apply_gloves(context, root, skin_id, seed=0, wear=0.01):
    """Put a cs.weapon glove skin on an agent (replacing earlier ones) and
    hide the agent's own gloves. Returns (glove object, warnings); raises
    RuntimeError when it cannot be done."""
    api = weapon_api()
    if api is None:
        raise RuntimeError("cs.weapon is not installed or not enabled")
    if root is None or root.type != "ARMATURE":
        raise RuntimeError("Gloves need an agent with an armature")
    info = api.skin_info(skin_id)
    if not info or not info.get("glove"):
        raise RuntimeError(f"{skin_id} is not a glove skin of the cs.weapon library")
    if not info.get("rig"):
        raise RuntimeError(f"No skeleton for {info['name']} in the cs.weapon library "
                           "(export it with --rig)")
    glove = api.spawn(context, skin_id, rigged=True, seed=seed, wear=wear)
    glove_arm = api.armature(glove) if glove is not None else None
    if glove_arm is None:
        if glove is not None:
            _remove_object(glove)
        raise RuntimeError(f"cs.weapon spawned {skin_id} without a skeleton")
    try:
        warnings = _check_bones(root, glove_arm)
    except RuntimeError:
        _remove_object(glove)
        bpy.data.objects.remove(glove_arm, do_unlink=True)
        raise
    _remove_worn(root)
    add_hand_bones(context, root, glove_arm)
    bind_to_agent(root, glove, glove_arm)
    glove[utils.PROP_GLOVE] = skin_id
    if "rig_path" in info:
        add_fingers(root, info["rig_path"])
    else:
        warnings.append("Update cs.weapon (0.8.5+) for the bare fingers of fingerless gloves")
    glove.name = f"{root.name} | {info['name']}"
    root.cs_agent.show_gloves = False
    return glove, warnings
