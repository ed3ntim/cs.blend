# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright (c) 2026 ed3n
"""Small shared helpers: add-on id, paths, preference access, agent lookup."""

import logging
import os

import bpy

# Package name as Blender sees it ("cs_agent" for legacy installs,
# "bl_ext.<repo>.cs_agent" for extensions). Used as AddonPreferences id.
ADDON_ID = __package__
# Name of the module towards a host add-on (cs.blend), whatever the package path.
MODULE_ID = "cs_agent"

ADDON_DIR = os.path.dirname(os.path.abspath(__file__))
# Only present in personal builds (tools/build_zip.py --with-agents).
BUNDLED_LIBRARY_DIR = os.path.join(ADDON_DIR, "agents", "bundled")
# Used while no library folder is set. Outside of Blender's folders: those are
# per Blender version, and uninstalling an extension deletes its user folder.
DEFAULT_LIBRARY_DIR = os.path.join(os.path.expanduser("~"), "cs-library", "cs_agent")

# Custom property keys.
PROP_AGENT_ID = "cs_agent_id"          # on the agent root (armature object)
PROP_MODEL = "cs_agent_model"          # on the root: source model path
PROP_PART = "cs_agent_part"            # on agent meshes: role (gltf.ROLE_*)
PROP_SLOTS = "cs_agent_slots"          # on patch materials: JSON list of PatchSlot
PROP_TEMPLATE = "cs_agent_template"    # on template collections: model key
PROP_COLLECTION = "cs_agent_collection"  # on the per-scene agent collection
PROP_DEFAULT_GLOVES = "cs_agent_default_gloves"  # False on gloves not from the model
PROP_GLOVE = "cs_agent_glove"          # on cs.weapon gloves of an agent: skin id
PROP_GLOVE_MESH = "cs_agent_glove_mesh"  # mesh name when the gloves were fitted
PROP_GLOVE_HANDS = "cs_agent_glove_hands"  # on the bare fingers of fingerless gloves
PROP_HANDS_KEY = "cs_agent_hands_key"  # on cached finger meshes: glove rig glb
PROP_SKIN = "cs_agent_skin"            # on the root: the agent's skin material
PROP_BONE_HEURISTIC = "cs_agent_bone_heuristic"  # on the root: glTF bone_heuristic of its import

AGENT_COLLECTION_NAME = "CS Agents"

log = logging.getLogger("cs_agent")


# Host add-on (cs.blend) when registered as its sub-module, else None.
# The host provides settings(module_id) and user_path(module_id, sub, create).
_host = None


def set_host(host):
    global _host
    _host = host


def get_host():
    return _host


def prefs():
    """The settings (preferences.CSAGENT_PG_settings) or None, e.g. while
    not registered. Standalone they hang off the add-on preferences, in host
    mode the host keeps them."""
    if _host is not None:
        return _host.settings(MODULE_ID)
    addon = bpy.context.preferences.addons.get(ADDON_ID)
    return getattr(addon.preferences, "settings", None) if addon else None


def user_path(sub="", create=True):
    """Folder for the add-on's own user data, or '' if there is none
    (legacy install without host)."""
    try:
        if _host is not None:
            return _host.user_path(MODULE_ID, sub, create=create) or ""
        getter = getattr(bpy.utils, "extension_path_user", None)
        if getter is not None and ADDON_ID.startswith("bl_ext."):
            return getter(ADDON_ID, path=sub, create=create)
    except (ValueError, RuntimeError, OSError):
        pass
    return ""


def library_target():
    """Library folder from the preferences or the default, existing or not."""
    settings = prefs()
    custom = settings.user_path if settings is not None else ""
    return bpy.path.abspath(custom) if custom else DEFAULT_LIBRARY_DIR


def user_library_dir():
    """The user library folder, or '' if it does not exist."""
    path = library_target()
    return path if os.path.isdir(path) else ""


def is_agent(obj):
    """True for the root of a spawned agent (its armature object)."""
    return obj is not None and PROP_AGENT_ID in obj


def agent_root(obj):
    """The agent an object belongs to (the object itself, a mesh part or a
    patch helper below it), or None."""
    while obj is not None:
        if is_agent(obj):
            return obj
        obj = obj.parent
    return None


def active_agent(context):
    """Agent of the active object (panel buttons act on it only)."""
    return agent_root(context.active_object)


def selected_agents(context):
    seen, out = set(), []
    objs = list(context.selected_objects)
    if context.active_object is not None:
        objs.append(context.active_object)
    for obj in objs:
        root = agent_root(obj)
        if root is not None and root.name not in seen:
            seen.add(root.name)
            out.append(root)
    return out


def agent_parts(root, role=None):
    """Mesh objects of an agent, optionally only one role."""
    return [c for c in root.children if c.type == "MESH" and PROP_PART in c
            and (role is None or c[PROP_PART] == role)]


def agent_collection(context):
    """Get (or create) the collection holding the agents of this scene.

    Every scene gets its own: a collection linked into two scenes shows
    the same objects in both."""
    scene = context.scene
    for coll in scene.collection.children_recursive:
        if PROP_COLLECTION in coll:
            return coll
    coll = bpy.data.collections.new(AGENT_COLLECTION_NAME)
    coll[PROP_COLLECTION] = True
    scene.collection.children.link(coll)
    return coll


def select_only(context, obj):
    for o in context.selected_objects:
        o.select_set(False)
    obj.select_set(True)
    context.view_layer.objects.active = obj


def report_warnings(op, warnings):
    if warnings:
        op.report({"WARNING"}, f"{len(warnings)} warning(s): {warnings[0]}")
        for w in warnings:
            log.warning(w)
