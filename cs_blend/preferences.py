# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright (c) 2026 ed3n
"""Suite preferences: one switch per module and the settings of every
loaded module.

The settings types come from the modules (module.SETTINGS), so the
AddonPreferences class is built at run time and rebuilt whenever the set
of loaded modules changes. Blender keeps the stored values of the add-on
across that (they live in the add-on's ID properties, not in the class),
also those of a module that is switched off for now."""

import bpy
from bpy.props import BoolProperty, PointerProperty, StringProperty

from . import catalog, loader, updates

ADDON_ID = loader.ADDON_ID


def settings_key(module_id):
    return "m_" + module_id


def use_key(module_id):
    return "use_" + module_id


def show_key(module_id):
    return "show_" + module_id


def get():
    """The suite preferences or None (not registered yet)."""
    addon = bpy.context.preferences.addons.get(ADDON_ID)
    return addon.preferences if addon else None


def _on_switch(self, context):
    # Not from inside an update of the class that is about to be rebuilt.
    bpy.app.timers.register(loader.apply, first_interval=0.0)


_STATUS_ICON = {
    loader.LOADED: "CHECKMARK",
    loader.DISABLED: "RADIOBUT_OFF",
    loader.STANDALONE: "INFO",
    loader.BLENDER: "ERROR",
    loader.MISSING: "INFO",
    loader.ERROR: "CANCEL",
}


def _draw(self, context):
    layout = self.layout
    updates.KIT.draw_update(layout)
    updates.KIT.draw_links(layout)
    layout.label(text="Modules", icon="PACKAGE")
    for info in catalog.MODULES:
        st = loader.state(info.id)
        if st.status == loader.MISSING:
            continue    # not part of this build
        box = layout.box()
        row = box.row(align=True)
        show = getattr(self, show_key(info.id))
        sub = row.row(align=True)
        sub.enabled = st.loaded
        sub.prop(self, show_key(info.id), text="", emboss=False,
                 icon="DOWNARROW_HLT" if show and st.loaded else "RIGHTARROW")
        row.prop(self, use_key(info.id), text="")
        version = info.version()
        row.label(text=f"{info.name} {version}" if version else info.name, icon=info.icon)
        if st.status == loader.LOADED:
            row.label(text="Active", icon=_STATUS_ICON[st.status])
        elif st.status != loader.DISABLED or not getattr(self, use_key(info.id)):
            row.label(text=st.message or "Off", icon=_STATUS_ICON[st.status])
        if st.loaded and show:
            settings = getattr(self, settings_key(info.id), None)
            draw_prefs = getattr(st.module, "draw_prefs", None)
            if settings is not None and draw_prefs is not None:
                col = box.column()
                try:
                    draw_prefs(col, settings)
                except Exception as exc:
                    col.label(text=f"Settings could not be drawn: {exc}", icon="ERROR")
    if "cs_anim" not in catalog.BY_ID:
        layout.box().label(text="cs.anim (coming soon): CS2 animations and more", icon="ACTION")


def _build_class(module_ids):
    ann = {"active_module": StringProperty(options={"HIDDEN"})}
    for info in catalog.MODULES:
        ann[use_key(info.id)] = BoolProperty(
            name=info.name, default=True, update=_on_switch,
            description=f"Load {info.name} as part of cs.blend")
        ann[show_key(info.id)] = BoolProperty(
            name="Show Settings", default=False, options={"HIDDEN"},
            description=f"Show the settings of {info.name}")
    for module_id in module_ids:
        module = loader.state(module_id).module
        ann[settings_key(module_id)] = PointerProperty(type=module.SETTINGS)
    return type("CSBLEND_AP_preferences", (bpy.types.AddonPreferences,), {
        "bl_idname": ADDON_ID,
        "__annotations__": ann,
        "draw": _draw,
        "__module__": __name__,
    })


_cls = None
_built_for = None


def rebuild(module_ids):
    """(Re-)register the preferences with settings for module_ids."""
    global _cls, _built_for
    module_ids = list(module_ids)
    if _cls is not None and _built_for == module_ids:
        return
    unregister()
    _cls = _build_class(module_ids)
    bpy.utils.register_class(_cls)
    _built_for = module_ids


def register():
    rebuild([])


def unregister():
    global _cls, _built_for
    if _cls is not None:
        bpy.utils.unregister_class(_cls)
        _cls, _built_for = None, None
