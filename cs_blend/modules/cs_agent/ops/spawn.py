# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright (c) 2026 ed3n
"""Creating agent objects: glTF import, templates, patch materials.

The first spawn of a model imports the .glb with Blender's glTF importer
(armature + skinned meshes) into a template collection that is not part of
any scene. First-person meshes (view-model arms and sleeves) stay in the
template but are not copied on spawn; ``first_person_parts`` adds them to
an agent on request (cs.anim's first-person view). Every spawn copies the
template: a new armature object with its own
armature data, and new mesh objects with their own mesh data whose
Armature modifiers point to the new armature. So every agent can be posed
and animated on its own, and the rig is exactly the one of the game.

Body materials with patch slots are copied per agent and get the patch
node chain (nodes/patch_nodes.py); all other materials are shared. Every
material gets the roughness control (nodes/surface_nodes.py), set per
agent through an object attribute.
"""

import json
import os
from types import SimpleNamespace

import bpy

from .. import api, utils
from ..library import gltf
from ..library import patches as P
from ..library import registry
from ..nodes import eye_nodes, patch_nodes, special_shader, surface_nodes

TEMPLATE_PREFIX = "cs.agent template "
TEMPLATE_VERSION = 5   # 2: first-person meshes kept in the template, 3: eyes, 4: gaze, 5: eye alpha
FP_GLOVES_GROUP = "cs_agent default gloves"   # first-person arm vertices of the model's own gloves
FP_GLOVES_MASK = "cs_agent default gloves"    # Mask modifier hiding them (with cs.weapon gloves)


def _mtime(path):
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0.0


def _bone_heuristic():
    prefs = utils.prefs()
    return prefs.bone_heuristic if prefs is not None else "TEMPERANCE"


def _template_key(agent, heuristic=None):
    return json.dumps([os.path.normcase(os.path.abspath(agent.model)),
                       round(_mtime(agent.model), 3), heuristic or _bone_heuristic(), TEMPLATE_VERSION])


def _strip_suffix(name):
    head, _, tail = name.rpartition(".")
    return head if head and tail.isdigit() and len(tail) == 3 else name


# ---------------------------------------------------------------------------
# Templates
# ---------------------------------------------------------------------------

def _find_template(key):
    for coll in bpy.data.collections:
        if coll.get(utils.PROP_TEMPLATE) == key and coll.objects:
            return coll
    return None


def _template_root(coll):
    for obj in coll.objects:
        if obj.get("cs_agent_template_root"):
            return obj
    return None


def _import_template(context, agent, heuristic=None):
    """Import the model into a new template collection. Returns it."""
    before = set(bpy.data.objects)
    heuristic = heuristic or _bone_heuristic()
    kwargs = {"filepath": agent.model, "bone_heuristic": heuristic}
    try:
        result = bpy.ops.import_scene.gltf(**kwargs, guess_original_bind_pose=True)
    except TypeError:  # option renamed / removed in a future importer
        result = bpy.ops.import_scene.gltf(**kwargs)
    if "FINISHED" not in result:
        raise RuntimeError(f"glTF import failed: {agent.model}")
    new_objs = [o for o in bpy.data.objects if o not in before]
    if not any(o.type == "MESH" for o in new_objs):
        for o in new_objs:
            bpy.data.objects.remove(o, do_unlink=True)
        raise RuntimeError(f"no mesh in {os.path.basename(agent.model)}")

    coll = bpy.data.collections.new(TEMPLATE_PREFIX + os.path.basename(agent.model))
    coll.use_fake_user = True
    coll[utils.PROP_TEMPLATE] = _template_key(agent, heuristic)
    for obj in new_objs:
        for user in list(obj.users_collection):
            user.objects.unlink(obj)
        coll.objects.link(obj)

    # Roles and full part names from the glTF (Blender 4.5 cuts long object names).
    try:
        nodes = gltf.mesh_nodes(gltf.read_json(agent.model))
    except ValueError:
        nodes = []
    for obj in new_objs:
        if obj.type != "MESH":
            continue
        mats = {_strip_suffix(m.name) for m in obj.data.materials if m is not None}
        node = gltf.resolve_node(obj.name, mats, nodes)
        obj[utils.PROP_PART] = node[1] if node else gltf.mesh_role(obj.name)
        obj["cs_agent_part_name"] = gltf.mesh_part(node[0] if node else obj.name)

    # Iris and pupil (the glTF export only has white eyeballs).
    lookup = _backing_lookup(agent)
    done = set()
    for obj in new_objs:
        if obj.type == "MESH" and obj.data.name not in done:
            done.add(obj.data.name)
            for msg in eye_nodes.setup_object(obj, _vmat_of, lookup):
                print("cs.agent:", msg)

    # The bare arm of the first-person parts carries the agent's skin tone:
    # kept for the fingers of fingerless gloves (ops/gloves.py).
    skin = next((m for o in new_objs if o.type == "MESH" and o[utils.PROP_PART] == gltf.ROLE_FIRSTPERSON
                 for m in o.data.materials if m is not None and _strip_suffix(m.name).startswith("bare_arm")),
                None)
    new_objs = [o for o in coll.objects]

    root = next((o for o in new_objs if o.type == "ARMATURE"), None)
    if root is None:  # unrigged model: an empty holds the parts
        root = bpy.data.objects.new(os.path.splitext(os.path.basename(agent.model))[0], None)
        root.empty_display_type = "PLAIN_AXES"
        root.empty_display_size = 0.2
        coll.objects.link(root)
        for obj in new_objs:
            if obj.parent is None and obj.type == "MESH":
                obj.parent = root
    root["cs_agent_template_root"] = True
    # cs.anim imports clips with the same heuristic, else bones and keys do not fit.
    root[utils.PROP_BONE_HEURISTIC] = heuristic
    if skin is not None:
        root[utils.PROP_SKIN] = skin  # ID property: keeps the material with the file
    for obj in coll.objects:
        if obj.type == "MESH" and obj.parent is not root and utils.PROP_PART in obj:
            del obj[utils.PROP_PART]  # not a part of the agent (e.g. a bone shape)
    return coll


def template_for(context, agent, heuristic=None):
    """(template collection, freshly imported?)"""
    key = _template_key(agent, heuristic)
    coll = _find_template(key)
    if coll is not None and _template_root(coll) is not None:
        return coll, False
    return _import_template(context, agent, heuristic), True


def clear_templates():
    """Remove all cached templates that no agent copies data from. Returns
    the number removed."""
    count = 0
    for coll in [c for c in bpy.data.collections if utils.PROP_TEMPLATE in c]:
        for obj in list(coll.objects):
            data = obj.data
            bpy.data.objects.remove(obj, do_unlink=True)
            if data is not None and data.users == 0:
                if isinstance(data, bpy.types.Mesh):
                    bpy.data.meshes.remove(data)
                elif isinstance(data, bpy.types.Armature):
                    bpy.data.armatures.remove(data)
        bpy.data.collections.remove(coll)
        count += 1
    return count


# ---------------------------------------------------------------------------
# Agents
# ---------------------------------------------------------------------------

def _copy_template(coll, target_coll):
    """Copy the template objects into ``target_coll``. Returns the new root."""
    src_root = _template_root(coll)
    sources = [src_root] + [o for o in coll.objects if o.parent is src_root and o.type == "MESH"
                            and o.get(utils.PROP_PART) != gltf.ROLE_FIRSTPERSON]
    mapping = _copy_objects(sources, target_coll)
    root = mapping[src_root]
    if "cs_agent_template_root" in root:
        del root["cs_agent_template_root"]
    return root


def _copy_objects(sources, target_coll, mapping=None):
    """Copies with own data, parents and Armature modifiers remapped."""
    mapping = {} if mapping is None else mapping
    new = []
    for obj in sources:
        cp = obj.copy()
        if obj.data is not None:
            cp.data = obj.data.copy()
        target_coll.objects.link(cp)
        mapping[obj] = cp
        new.append((obj, cp))
    for obj, cp in new:
        if obj.parent in mapping:
            cp.parent = mapping[obj.parent]
            cp.matrix_parent_inverse = obj.matrix_parent_inverse.copy()
        for mod in cp.modifiers:
            if mod.type == "ARMATURE" and mod.object in mapping:
                mod.object = mapping[mod.object]
    return mapping


def first_person_parts(context, root, create=True):
    """The first-person meshes (view-model arms, sleeves) of an agent, bound
    to its armature. With ``create`` they are copied from the agent's
    template (imported again if needed, with the agent's bone heuristic)
    when the agent has none yet. Returns [] for models without them."""
    have = utils.agent_parts(root, gltf.ROLE_FIRSTPERSON)
    if have or not create or not root.get(utils.PROP_MODEL):
        return have
    entry = agent_of(root) or SimpleNamespace(model=root[utils.PROP_MODEL], name=root.name, origin="",
                                              textures={})
    if not os.path.isfile(entry.model):
        raise RuntimeError(f"model not found: {entry.model}")
    coll, _fresh = template_for(context, entry, root.get(utils.PROP_BONE_HEURISTIC))
    src_root = _template_root(coll)
    sources = [o for o in coll.objects if o.parent is src_root and o.type == "MESH"
               and o.get(utils.PROP_PART) == gltf.ROLE_FIRSTPERSON]
    target = root.users_collection[0] if root.users_collection else context.scene.collection
    mapping = _copy_objects(sources, target, {src_root: root})
    out = []
    for obj in sources:
        cp = mapping[obj]
        cp.name = f"{root.name} {obj.get('cs_agent_part_name') or gltf.mesh_part(obj.name)}"
        _mask_default_gloves(cp)
        out.append(cp)
    surface_nodes.setup_objects(out)
    surface_nodes.apply(root)
    eye_nodes.setup_gaze(root, out)
    from . import agent_ops
    agent_ops.apply_part_visibility(root)
    return out


def _mask_default_gloves(obj):
    """Vertex group of the faces with the model's own glove materials plus an
    inverted Mask modifier on it, so the gloves can go while the bare arm
    stays (switched in agent_ops.apply_part_visibility)."""
    glove_slots = {i for i, m in enumerate(obj.data.materials)
                   if m is not None and _strip_suffix(m.name).startswith("glove")}
    if not glove_slots:
        return None
    verts = sorted({v for p in obj.data.polygons if p.material_index in glove_slots for v in p.vertices})
    group = obj.vertex_groups.get(FP_GLOVES_GROUP) or obj.vertex_groups.new(name=FP_GLOVES_GROUP)
    group.add(verts, 1.0, "REPLACE")
    mod = obj.modifiers.get(FP_GLOVES_MASK) or obj.modifiers.new(FP_GLOVES_MASK, "MASK")
    mod.vertex_group = FP_GLOVES_GROUP
    mod.invert_vertex_group = True
    return mod


def remove_first_person(root):
    """Delete the first-person meshes of an agent. Returns how many."""
    parts = utils.agent_parts(root, gltf.ROLE_FIRSTPERSON)
    for obj in parts:
        mesh = obj.data
        bpy.data.objects.remove(obj, do_unlink=True)
        if mesh is not None and mesh.users == 0:
            bpy.data.meshes.remove(mesh)
    return len(parts)


def _vmat_of(mat):
    if mat is None or "vmat" not in mat:
        return None
    value = mat["vmat"]
    try:
        return value.to_dict()
    except AttributeError:
        return dict(value) if isinstance(value, dict) else None


def _backing_lookup(agent):
    dirs = [os.path.dirname(agent.model)]
    if agent.origin and os.path.isfile(agent.origin) and agent.origin != agent.model:
        dirs.append(os.path.dirname(agent.origin))

    def lookup(vtex):
        if not vtex:
            return ""
        stem = os.path.splitext(os.path.basename(vtex.replace("\\", "/")))[0]
        path = agent.textures.get(stem, "")
        if path and os.path.isfile(path):
            return path
        return gltf.texture_file(vtex, dirs)
    return lookup


def _setup_patches(root, agent):
    """Per-agent copies of the body materials with patch slots, and the
    slot list on the root. Returns warnings."""
    warnings = []
    state = root.cs_agent
    state.patches.clear()
    lookup = _backing_lookup(agent)
    done = {}
    for obj in utils.agent_parts(root):
        mesh = obj.data
        uv_map = mesh.uv_layers[0].name if mesh.uv_layers else "UVMap"
        for i, mat in enumerate(mesh.materials):
            source = _strip_suffix(mat.name) if mat else ""
            slots = P.slots_from_vmat(_vmat_of(mat), source)
            if not slots:
                continue
            if mat.name not in done:
                own = mat.copy()
                own.name = f"{root.name} {source}"
                own[patch_nodes.PROP_SOURCE] = source
                special_shader.remove(own)  # patches go before the effects
                warnings += patch_nodes.setup_material(own, slots, uv_map, lookup)
                done[mat.name] = own
                for slot in slots:
                    item = state.patches.add()
                    item.name = slot.label if len(done) == 1 else f"{slot.label} ({source})"
                    item.index = slot.index
                    item.material = source
            mesh.materials[i] = done[mat.name]
    return warnings


def create_agent(context, agent, show_defusekit=False):
    """New agent at the world origin, facing -Y. Returns (root, warnings)."""
    if not agent.model or not os.path.isfile(agent.model):
        raise RuntimeError(f"model not found: {agent.model or agent.name}")
    coll, _fresh = template_for(context, agent)
    target = bpy.data.collections.new(agent.name)
    utils.agent_collection(context).children.link(target)
    root = _copy_template(coll, target)
    root.name = agent.name
    root[utils.PROP_AGENT_ID] = agent.id
    root[utils.PROP_MODEL] = agent.model
    state = root.cs_agent
    state.agent_id = agent.id
    state["show_defusekit"] = bool(show_defusekit)
    if root.type == "ARMATURE":
        root.data.name = agent.name
        root.show_in_front = False
    for obj in utils.agent_parts(root):
        obj.name = f"{agent.name} {obj.get('cs_agent_part_name') or gltf.mesh_part(obj.name)}"
    surface_nodes.setup_objects(utils.agent_parts(root))
    warnings = _setup_patches(root, agent)
    surface_nodes.apply(root)
    eye_nodes.setup_gaze(root, utils.agent_parts(root))
    from . import agent_ops
    agent_ops.apply_part_visibility(root)
    api.notify_spawned(root)
    return root, warnings


def agent_of(root):
    """Catalog entry of an agent object (None if the library lacks it)."""
    if not utils.is_agent(root):
        return None
    return registry.get_catalog().get(root.get(utils.PROP_AGENT_ID, ""))


def delete_agent(root):
    """Remove an agent with its parts, its data and its collection."""
    colls = [c for c in root.users_collection if utils.PROP_COLLECTION not in c]
    objs = [root] + list(root.children_recursive)
    datas = [o.data for o in objs if o.data is not None]
    mats = {m for o in objs if o.type == "MESH" for m in o.data.materials
            if patch_nodes.is_patch_material(m)}
    for obj in objs:
        bpy.data.objects.remove(obj, do_unlink=True)
    for data in datas:
        if data.users == 0:
            if isinstance(data, bpy.types.Mesh):
                bpy.data.meshes.remove(data)
            elif isinstance(data, bpy.types.Armature):
                bpy.data.armatures.remove(data)
    for mat in mats:
        if mat.users == 0:
            bpy.data.materials.remove(mat)
    for coll in colls:
        if not coll.objects and not coll.children:
            bpy.data.collections.remove(coll)
