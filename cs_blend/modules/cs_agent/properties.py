# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright (c) 2026 ed3n
"""Property groups.

* ``WindowManager.cs_agent``   runtime library state (list mirrors,
  filters, selection). Not saved in .blend files, rebuilt from the catalog.
* ``Scene.cs_agent_place``     placement settings for new agents.
* ``Object.cs_agent``          per-agent state on the agent root
  (armature object): scale, rotation, visible parts and the patch slots.
  The update callbacks apply changes immediately.
"""

import bpy
from bpy.props import (
    BoolProperty, CollectionProperty, EnumProperty, FloatProperty,
    FloatVectorProperty, IntProperty, PointerProperty, StringProperty,
)

# Dynamic enum items must stay referenced from Python, otherwise Blender may
# read freed strings. The registry refreshes these lists.
_collection_items = [("ALL", "All Collections", "")]
_patch_collection_items = [("ALL", "All Patch Collections", "")]
_glove_type_items = [("ALL", "All Gloves", "")]


def set_glove_type_items(names):
    _glove_type_items[:] = [("ALL", "All Gloves", "")] + [(n, n, f"Only {n}") for n in names]


def _glove_type_enum(self, context):
    return _glove_type_items


def _on_glove_filter_change(self, context):
    from .ops import gloves
    gloves.sync_glove_items(self)


def set_collection_items(names):
    _collection_items[:] = [("ALL", "All Collections", "")] + [
        (n, n, f"Only agents from {n}") for n in names]


def set_patch_collection_items(names):
    _patch_collection_items[:] = [("ALL", "All Patch Collections", "")] + [
        (n, n, f"Only patches from {n}") for n in names]


def _collection_enum(self, context):
    return _collection_items


def _patch_collection_enum(self, context):
    return _patch_collection_items


def _on_filter_change(self, context):
    from .library import registry
    registry.sync_items(self)


def _on_patch_filter_change(self, context):
    from .library import registry
    registry.sync_patch_items(self)


def _on_select(self, context):
    from .library import registry
    registry.on_selection_changed(self)


def _on_patch_select(self, context):
    from .library import registry
    registry.on_patch_selection_changed(self)


TEAM_FILTER_ITEMS = [
    ("ALL", "Both Teams", "Agents of both teams"),
    ("CT", "CT", "Only Counter-Terrorists"),
    ("T", "T", "Only Terrorists"),
]


class CSAGENT_PG_item(bpy.types.PropertyGroup):
    """Mirror of one catalog agent, displayed by the UIList."""
    # ``name`` (built in) holds the display name.
    agent_id: StringProperty()
    team: StringProperty()
    faction: StringProperty()
    rarity: StringProperty()
    patchable: BoolProperty(description="The agent has patch slots")
    has_missing: BoolProperty(description="The model file is missing")


class CSAGENT_PG_patch_item(bpy.types.PropertyGroup):
    """Mirror of one catalog patch."""
    patch_id: StringProperty()
    collection: StringProperty()
    rarity: StringProperty()


class CSAGENT_PG_glove_item(bpy.types.PropertyGroup):
    """One glove skin of cs.weapon (with skeleton), shown in the picker."""
    skin_id: StringProperty()
    glove_type: StringProperty()


class CSAGENT_PG_state(bpy.types.PropertyGroup):
    items: CollectionProperty(type=CSAGENT_PG_item)
    index: IntProperty(name="Agent", default=0, update=_on_select)
    search: StringProperty(
        name="Search", description="Filter by name, faction, collection, team or rarity "
                                   "(all words must match)",
        options={"TEXTEDIT_UPDATE"}, update=_on_filter_change,
    )
    filter_team: EnumProperty(name="Team", items=TEAM_FILTER_ITEMS, default="ALL",
                              update=_on_filter_change)
    filter_collection: EnumProperty(name="Collection", description="Filter by agent collection",
                                    items=_collection_enum, update=_on_filter_change)

    patch_items: CollectionProperty(type=CSAGENT_PG_patch_item)
    patch_index: IntProperty(name="Patch", default=0, update=_on_patch_select)
    patch_search: StringProperty(
        name="Search Patches", description="Filter patches by name, collection or rarity",
        options={"TEXTEDIT_UPDATE"}, update=_on_patch_filter_change,
    )
    patch_collection: EnumProperty(name="Patch Collection", items=_patch_collection_enum,
                                   update=_on_patch_filter_change)
    glove_items: CollectionProperty(type=CSAGENT_PG_glove_item)
    glove_index: IntProperty(name="Gloves", default=0)
    glove_search: StringProperty(
        name="Search Gloves", description="Filter glove skins by name",
        options={"TEXTEDIT_UPDATE"}, update=_on_glove_filter_change,
    )
    glove_type: EnumProperty(name="Glove Type", items=_glove_type_enum, update=_on_glove_filter_change)
    glove_seed: IntProperty(name="Pattern", default=0, min=0, max=1000,
                            description="Pattern template (paint seed) of the new gloves")
    glove_wear: FloatProperty(name="Float", default=0.01, min=0.0, max=1.0, precision=6,
                              description="Wear of the new gloves (float value)")


class CSAGENT_PG_place(bpy.types.PropertyGroup):
    """Settings for new agents (Placement panel)."""
    scale: FloatProperty(
        name="Scale", default=1.0, min=0.001, soft_max=10.0,
        description="Scale of new agents. 1.0 = CS2 size in meters (about 1.8 m tall)",
    )
    rotation: FloatProperty(
        name="Rotation", subtype="ANGLE", default=0.0,
        description="Rotation around the vertical axis. 0 = facing -Y (Blender front view)",
    )
    align_to_surface: BoolProperty(
        name="Align to Surface", default=False,
        description="On Selected: stand along the surface normal instead of upright",
    )
    parent_to_target: BoolProperty(
        name="Parent to Target", default=False,
        description="On Selected: parent the agent to the object it stands on",
    )
    show_defusekit: BoolProperty(
        name="Defuse Kit", default=False,
        description="Show the defuse kit of CT agents",
    )


def _on_transform(self, context):
    from .ops import agent_ops
    agent_ops.apply_transform(self.id_data)


def _on_parts(self, context):
    from .ops import agent_ops
    agent_ops.apply_part_visibility(self.id_data)


def _on_roughness(self, context):
    from .nodes import surface_nodes
    surface_nodes.apply(self.id_data)


def _on_special_shader(self, context):
    from .nodes import special_shader
    special_shader.apply(self.id_data)


SPECIAL_SHADER_ITEMS = [
    ("NONE", "None", "No special shader"),
    ("RAIN", "Rain", "Wetness and water drops from the character shader (de_train)"),
    ("FROST", "Frost", "Frost and ice crystals from the character shader (de_cbble)"),
]


def _on_patch(self, context):
    from .nodes import patch_nodes
    patch_nodes.apply_slot(self.id_data, self)


class CSAGENT_PG_patch_slot(bpy.types.PropertyGroup):
    """One patch slot of an agent. Settings are relative to the slot the
    model defines (size factor, extra rotation, center nudge)."""
    # ``name`` (built in) holds the slot label ("Patch 1").
    index: IntProperty()
    material: StringProperty(description="Body material holding the slot")
    enabled: BoolProperty(name="Show", default=False, update=_on_patch,
                          description="Show the patch in this slot")
    patch_id: StringProperty(description="Catalog id of the applied patch ('' = custom image)")
    patch_name: StringProperty(name="Patch")
    image_path: StringProperty(name="Image", subtype="FILE_PATH", update=_on_patch,
                               description="Patch image (RGBA, alpha = patch shape)")
    size: FloatProperty(name="Size", default=1.0, min=0.05, soft_max=3.0, update=_on_patch,
                        description="Size relative to the slot of the model")
    rotation: FloatProperty(name="Rotation", subtype="ANGLE", default=0.0, update=_on_patch,
                            description="Extra rotation of the patch")
    offset: FloatVectorProperty(name="Offset", size=2, default=(0.0, 0.0), step=0.1,
                                precision=4, update=_on_patch,
                                description="Move the patch center (UV units)")
    show_backing: BoolProperty(name="Backing", default=True, update=_on_patch,
                               description="Show the fabric backing behind the patch")


class CSAGENT_PG_agent(bpy.types.PropertyGroup):
    """State of a spawned agent, stored on its root (armature object)."""
    agent_id: StringProperty()
    scale: FloatProperty(name="Scale", default=1.0, min=0.001, soft_max=10.0, update=_on_transform)
    rotation: FloatProperty(name="Rotation", subtype="ANGLE", default=0.0, update=_on_transform,
                            description="Rotation around the agent's vertical axis")
    show_defusekit: BoolProperty(name="Defuse Kit", default=False, update=_on_parts)
    show_gloves: BoolProperty(name="Gloves", default=True, update=_on_parts,
                              description="Show the agent's own gloves (hidden while it wears "
                                          "gloves from cs.weapon)")
    roughness_min: FloatProperty(
        name="Min Roughness", default=0.0, min=0.0, max=1.0, subtype="FACTOR", update=_on_roughness,
        description="Lowest roughness of the agent's materials. The texture is remapped to this "
                    "value .. 1, so higher values look less glossy. 0 = as imported",
    )
    patches: CollectionProperty(type=CSAGENT_PG_patch_slot)
    patch_index: IntProperty(name="Patch Slot", default=0)

    special_shader: EnumProperty(
        name="Special Shader", items=SPECIAL_SHADER_ITEMS, default="NONE", update=_on_special_shader,
        description="Extra shader the game puts on agents in the rain or the frost")
    rain_wetness: FloatProperty(
        name="Wetness", default=1.0, min=0.0, max=1.0, subtype="FACTOR", update=_on_special_shader,
        description="How wet the agent is (the game's rain exposure)")
    rain_water: FloatProperty(
        name="Water Level", default=0.0, min=0.0, soft_max=1.5, unit="LENGTH", update=_on_special_shader,
        description="Water the agent stands in, from the feet up: wet below it. 0 = none")
    rain_time: FloatProperty(
        name="Time", default=0.0, unit="TIME_ABSOLUTE", update=_on_special_shader,
        description="Rain timer in seconds: drops come and go over time")
    rain_speed: FloatProperty(
        name="Speed", default=1.0, min=0.0, soft_max=3.0, update=_on_special_shader,
        description="How fast the drops come and go")
    rain_animate: BoolProperty(
        name="Animate", default=False, update=_on_special_shader,
        description="Drive the rain timer from the frame (Time is added as offset)")
    frost_amount: FloatProperty(
        name="Frost", default=1.0, min=0.0, max=1.0, subtype="FACTOR", update=_on_special_shader,
        description="How far the frost has grown (lower legs first, then rough parts like cloth, "
                    "metal last)")
    frost_melt: FloatProperty(
        name="Melt", default=0.0, min=0.0, max=1.0, subtype="FACTOR", update=_on_special_shader,
        description="Melt water on the frost: wet, glossy crystals (only as much as there is frost)")


_classes = (CSAGENT_PG_item, CSAGENT_PG_patch_item, CSAGENT_PG_glove_item, CSAGENT_PG_state, CSAGENT_PG_place,
            CSAGENT_PG_patch_slot, CSAGENT_PG_agent)


def register():
    for cls in _classes:
        bpy.utils.register_class(cls)
    bpy.types.WindowManager.cs_agent = PointerProperty(type=CSAGENT_PG_state)
    bpy.types.Scene.cs_agent_place = PointerProperty(type=CSAGENT_PG_place)
    bpy.types.Object.cs_agent = PointerProperty(type=CSAGENT_PG_agent)


def unregister():
    del bpy.types.Object.cs_agent
    del bpy.types.Scene.cs_agent_place
    del bpy.types.WindowManager.cs_agent
    for cls in reversed(_classes):
        bpy.utils.unregister_class(cls)

