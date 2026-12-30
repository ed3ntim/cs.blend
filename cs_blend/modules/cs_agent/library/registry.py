# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright (c) 2026 ed3n
"""Blender glue for the catalog: the shared Catalog instance, preview icons
and syncing the WindowManager list mirrors (agents and patches)."""

import bpy
import bpy.utils.previews
from bpy.app.handlers import persistent

from .. import properties, utils
from . import catalog as C

_catalog = C.Catalog()
_previews = None  # bpy.utils.previews collection, keyed by agent / patch id
_loaded = False

# The UI lists mirror only the filtered result (keeps big libraries fast).
MAX_LIST_ITEMS = 500
_match_count = 0
_patch_match_count = 0


def get_catalog():
    return _catalog


def is_loaded():
    return _loaded


def refresh(context=None):
    """Reload the bundled and the user library and rebuild the UI lists."""
    global _loaded
    context = context or bpy.context
    _catalog.load(utils.user_library_dir(), utils.BUNDLED_LIBRARY_DIR)
    _loaded = True
    properties.set_collection_items(_catalog.collections())
    properties.set_patch_collection_items(_catalog.patch_collections())
    if _previews is not None:
        _previews.clear()
    wm = getattr(context, "window_manager", None)
    if wm is not None:
        sync_items(wm.cs_agent)
        sync_patch_items(wm.cs_agent)
    for msg in _catalog.report.warnings:
        utils.log.warning(msg)
    return _catalog


# ---------------------------------------------------------------------------
# Agent list
# ---------------------------------------------------------------------------

def match_count():
    return _match_count


def patch_match_count():
    return _patch_match_count


def _filtered(state):
    prefs = utils.prefs()
    include_incomplete = prefs.include_incomplete if prefs else True
    team = "" if state.filter_team == "ALL" else state.filter_team
    collection = "" if state.filter_collection == "ALL" else state.filter_collection
    for agent in _catalog.filter(state.search, team, collection):
        missing = bool(agent.missing_files())
        if missing and not include_incomplete:
            continue
        yield agent, missing


def sync_items(state):
    """Copy the filtered agents (at most MAX_LIST_ITEMS) into the
    CollectionProperty shown by the UIList, keeping the selection."""
    global _match_count
    selected = selected_id(state)
    state.items.clear()
    _match_count = 0
    for agent, missing in _filtered(state):
        _match_count += 1
        if _match_count > MAX_LIST_ITEMS:
            continue
        item = state.items.add()
        item.name = agent.name
        item.agent_id = agent.id
        item.team = agent.team
        item.faction = agent.faction
        item.rarity = agent.rarity
        item.patchable = agent.patchable
        item.has_missing = missing
    for i, item in enumerate(state.items):
        if item.agent_id == selected:
            state["index"] = i  # bypass the update callback
            break
    else:
        state["index"] = 0
    # The dynamic enum may now point past its items.
    if state.get("filter_collection", 0) >= len(properties._collection_items):
        state["filter_collection"] = 0


def selected_id(state):
    if 0 <= state.index < len(state.items):
        return state.items[state.index].agent_id
    return ""


def selected_agent(context):
    return _catalog.get(selected_id(context.window_manager.cs_agent))


def on_selection_changed(state):
    # Previews load lazily; touching the icon here starts loading early.
    preview_icon(_catalog.get(selected_id(state)))


# ---------------------------------------------------------------------------
# Patch list
# ---------------------------------------------------------------------------

def sync_patch_items(state):
    global _patch_match_count
    selected = selected_patch_id(state)
    state.patch_items.clear()
    _patch_match_count = 0
    collection = "" if state.patch_collection == "ALL" else state.patch_collection
    for patch in _catalog.filter_patches(state.patch_search, collection):
        _patch_match_count += 1
        if _patch_match_count > MAX_LIST_ITEMS:
            continue
        item = state.patch_items.add()
        item.name = patch.name
        item.patch_id = patch.id
        item.collection = patch.collection
        item.rarity = patch.rarity
    for i, item in enumerate(state.patch_items):
        if item.patch_id == selected:
            state["patch_index"] = i
            break
    else:
        state["patch_index"] = 0
    if state.get("patch_collection", 0) >= len(properties._patch_collection_items):
        state["patch_collection"] = 0


def selected_patch_id(state):
    if 0 <= state.patch_index < len(state.patch_items):
        return state.patch_items[state.patch_index].patch_id
    return ""


def selected_patch(context):
    return _catalog.get_patch(selected_patch_id(context.window_manager.cs_agent))


def on_patch_selection_changed(state):
    preview_icon(_catalog.get_patch(selected_patch_id(state)))


# ---------------------------------------------------------------------------
# Previews
# ---------------------------------------------------------------------------

def preview_icon(entry):
    """icon_id for an agent's inventory image or a patch image (0 if none)."""
    if _previews is None or entry is None:
        return 0
    path = entry.preview if isinstance(entry, C.Patch) else entry.icon
    if not path:
        return 0
    if entry.id not in _previews:
        try:
            _previews.load(entry.id, path, "IMAGE")
        except (OSError, KeyError, RuntimeError):
            return 0
    return _previews[entry.id].icon_id


def preview_file(key, path):
    """icon_id for any image file under a key of its own (0 if none)."""
    if _previews is None or not path:
        return 0
    if key not in _previews:
        try:
            _previews.load(key, path, "IMAGE")
        except (OSError, KeyError, RuntimeError):
            return 0
    return _previews[key].icon_id


# ---------------------------------------------------------------------------
# Handlers / registration
# ---------------------------------------------------------------------------

@persistent
def _on_load_post(_dummy):
    # The WindowManager is replaced when a file is loaded: refill the lists
    # from the catalog in memory, no need to rescan the disk.
    if _loaded:
        sync_items(bpy.context.window_manager.cs_agent)
        sync_patch_items(bpy.context.window_manager.cs_agent)
    else:
        refresh(bpy.context)


def _deferred_refresh():
    try:
        refresh(bpy.context)
    except Exception as exc:  # never let a timer raise
        utils.log.error("cs.agent: library refresh failed: %s", exc)
    return None


def register():
    global _previews
    _previews = bpy.utils.previews.new()
    bpy.app.handlers.load_post.append(_on_load_post)
    # bpy.context is restricted during register(); refresh right after.
    bpy.app.timers.register(_deferred_refresh, first_interval=0.1)


def unregister():
    global _previews
    if _on_load_post in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load_post)
    if bpy.app.timers.is_registered(_deferred_refresh):
        bpy.app.timers.unregister(_deferred_refresh)
    if _previews is not None:
        bpy.utils.previews.remove(_previews)
        _previews = None
