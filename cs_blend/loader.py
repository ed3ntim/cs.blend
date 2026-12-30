# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright (c) 2026 ed3n
"""Loads the vendored modules (cs_blend/modules/<id>/) as sub-packages.

Per module: skipped when switched off in the preferences, when the same
add-on is enabled on its own (same operator names), when Blender is older
than its blender_version_min, or when it is not part of this build. A
module that fails to register is logged and skipped, the others run.

Every loaded module gets the Host (settings and user folder). Its sidebar
panels move into one tab (CATEGORY) and only show while it is the module
chosen in the switcher (ui.py)."""

import importlib
import logging
import os

import bpy

from . import catalog

ADDON_ID = __package__
CATEGORY = "cs.blend"

log = logging.getLogger("cs_blend")

LOADED = "LOADED"
DISABLED = "DISABLED"
STANDALONE = "STANDALONE"
BLENDER = "BLENDER"
MISSING = "MISSING"
ERROR = "ERROR"


class ModuleState:
    def __init__(self, info):
        self.info = info
        self.status = DISABLED
        self.message = ""
        self.module = None   # the imported package while LOADED

    @property
    def loaded(self):
        return self.status == LOADED


_states = {info.id: ModuleState(info) for info in catalog.MODULES}


def state(module_id):
    return _states[module_id]


def loaded_ids():
    return [mid for mid, s in _states.items() if s.loaded]


def blender_version():
    """bpy.app.version, a function so tests can pretend another version."""
    return tuple(bpy.app.version)


# -- host ----------------------------------------------------------------------

class Host:
    """What a module gets as ``register(host)``: its settings (kept in the
    suite preferences) and a user folder of its own."""

    def settings(self, module_id):
        from . import preferences
        prefs = preferences.get()
        return getattr(prefs, preferences.settings_key(module_id), None) if prefs else None

    def user_path(self, module_id, sub="", create=True):
        path = os.path.join(module_id, sub) if sub else module_id
        getter = getattr(bpy.utils, "extension_path_user", None)
        try:
            if getter is not None and ADDON_ID.startswith("bl_ext."):
                return getter(ADDON_ID, path=path, create=create)
            return bpy.utils.user_resource("CONFIG", path=os.path.join(ADDON_ID, path), create=create)
        except (ValueError, RuntimeError, OSError):
            return ""


HOST = Host()


# -- checks --------------------------------------------------------------------

def _installed(key):
    """The add-on package exists (loaded or importable). An add-on can stay
    listed as enabled after its files are gone."""
    import importlib.util
    import sys
    if key in sys.modules:
        return True
    try:
        return importlib.util.find_spec(key) is not None
    except (ImportError, ValueError):
        return False


def standalone_key(module_id):
    """Key of the same add-on enabled on its own ("cs_sticker" or
    "bl_ext.<repo>.cs_sticker"), or None. The preferences list every
    enabled add-on even before it is registered, so the start order of
    the add-ons does not matter."""
    own = ADDON_ID + "."
    for addon in bpy.context.preferences.addons:
        key = addon.module
        if key.startswith(own):
            continue
        if key == module_id or (key.startswith("bl_ext.") and key.endswith("." + module_id)):
            if _installed(key):
                return key
    return None


def _blocker(info):
    """(status, message) that keeps a module from loading, or None."""
    if not os.path.isfile(os.path.join(info.path, "__init__.py")):
        return MISSING, "Not part of this build"
    key = standalone_key(info.id)
    if key is not None:
        return STANDALONE, f"{info.name} is enabled on its own, disable it there to use it here"
    need = info.blender_min()
    if blender_version()[:3] < need:
        return BLENDER, "Needs Blender %d.%d or newer" % need[:2]
    return None


# -- sidebar -------------------------------------------------------------------

def _module_panels(package):
    """Registered sidebar panels (3D Viewport, UI region) of a package,
    parents before children."""
    found = []

    def walk(cls):
        for sub in cls.__subclasses__():
            if (sub.__module__.startswith(package + ".") and sub.is_registered
                    and getattr(sub, "bl_space_type", "") == "VIEW_3D"
                    and getattr(sub, "bl_region_type", "") == "UI"):
                found.append(sub)
            walk(sub)

    walk(bpy.types.Panel)
    ids = {getattr(p, "bl_idname", "") or p.__name__: p for p in found}

    def depth(panel):
        d, parent = 0, getattr(panel, "bl_parent_id", "")
        while parent in ids and d < 16:
            d += 1
            parent = getattr(ids[parent], "bl_parent_id", "")
        return d

    return sorted(dict.fromkeys(found), key=depth)


def active_module():
    """Module chosen in the switcher, or the first loaded one."""
    from . import preferences
    prefs = preferences.get()
    loaded = loaded_ids()
    chosen = prefs.active_module if prefs else ""
    if chosen in loaded:
        return chosen
    return loaded[0] if loaded else ""


def _gated_poll(module_id, original):
    def poll(cls, context):
        if active_module() != module_id:
            return False
        return original(context) if original is not None else True
    return classmethod(poll)


def _move_panels(module_id, package):
    """Re-register the module's top-level sidebar panels in the suite tab,
    visible only while the module is active. Children follow their
    parent, so they keep their own poll."""
    panels = _module_panels(package)
    for panel in reversed(panels):
        bpy.utils.unregister_class(panel)
    for panel in panels:
        if not getattr(panel, "bl_parent_id", ""):
            if "_csblend_poll" not in panel.__dict__:
                panel._csblend_poll = getattr(panel, "poll", None)
            panel.bl_category = CATEGORY
            panel.poll = _gated_poll(module_id, panel._csblend_poll)
        bpy.utils.register_class(panel)


# -- load / unload ---------------------------------------------------------------

def _package(module_id):
    return f"{ADDON_ID}.modules.{module_id}"


def load(module_id):
    st = _states[module_id]
    if st.loaded:
        return True
    blocked = _blocker(st.info)
    if blocked is not None:
        st.status, st.message = blocked
        return False
    try:
        module = importlib.import_module(_package(module_id))
        module.register(HOST)
    except Exception as exc:  # a broken module must not take the others down
        log.exception("cs.blend: %s failed to register", module_id)
        st.status, st.message = ERROR, f"Failed to register: {exc}"
        _cleanup(module_id)
        return False
    st.module, st.status, st.message = module, LOADED, ""
    try:
        _move_panels(module_id, _package(module_id))
    except Exception:
        log.exception("cs.blend: could not move the panels of %s", module_id)
    return True


def _cleanup(module_id):
    """After a failed register: unregister what got registered."""
    import sys
    module = sys.modules.get(_package(module_id))
    if module is not None and hasattr(module, "unregister"):
        try:
            module.unregister()
        except Exception:
            pass


def unload(module_id):
    st = _states[module_id]
    if not st.loaded:
        return
    try:
        st.module.unregister()
    except Exception:
        log.exception("cs.blend: %s failed to unregister", module_id)
    st.module, st.status, st.message = None, DISABLED, ""


def wanted(prefs, module_id):
    from . import preferences
    return prefs is None or getattr(prefs, preferences.use_key(module_id), True)


def apply():
    """Bring the loaded modules in line with the switches in the
    preferences. The preferences point to the settings of the loaded
    modules, so they are rebuilt around every change."""
    from . import preferences
    prefs = preferences.get()
    target = [m.id for m in catalog.MODULES if wanted(prefs, m.id)]
    keep = [mid for mid in loaded_ids() if mid in target]
    if keep != loaded_ids():
        preferences.rebuild(keep)  # before the settings types go away
        for mid in reversed(loaded_ids()):
            if mid not in target:
                unload(mid)
    for info in catalog.MODULES:
        st = _states[info.id]
        if info.id in target:
            load(info.id)
        elif not st.loaded:
            st.status, st.message = DISABLED, ""
    preferences.rebuild(loaded_ids())
    return None  # also used as one-shot timer


def unload_all():
    for mid in reversed(loaded_ids()):
        unload(mid)
    for st in _states.values():
        st.status, st.message = DISABLED, ""
