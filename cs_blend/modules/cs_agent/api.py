# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright (c) 2026 ed3n
"""Public API for partner add-ons (planned: cs.weapon, cs.anim).

Import it through the add-on module so it works for legacy installs and
extensions alike::

    import sys
    mod = next(m for k, m in sys.modules.items()
               if k == "cs_agent" or k.endswith(".cs_agent"))
    api = mod.api
    if api.API_VERSION >= 1:
        for agent in api.agents(bpy.context.scene):
            hand = api.bone(agent, "hand_r")

Stable within an ``API_VERSION``. What it offers:

* Finding agents and their parts: ``agents``, ``agent_root``, ``parts``,
  ``glove_objects``, ``team``.
* The rig: ``bone_map`` (canonical name -> bone of this model, see
  library/rig.py), ``bone``, ``hand_bones``, ``rest_pose``.
* Binding: ``bind_mesh`` skins a mesh with CS2 bone weights (for example a
  glove model from ``agents/models/shared/arms/``) to an agent's armature;
  ``attach_to_bone`` parents a rigid object to a bone.
* Gloves: ``wear_gloves`` puts a cs.weapon glove skin on an agent (bound
  to its rig), ``remove_gloves`` goes back to the agent's own,
  ``worn_gloves`` lists them; ``set_default_gloves_visible`` hides the
  agent's own gloves when another add-on supplies them.
* Providers: ``register_provider("gloves" | "animation", provider)`` puts
  a provider's UI into the "Integrations" panel of the active agent. A
  provider is any object with ``label`` (str), ``draw(layout, context,
  agent)`` and optionally ``poll(agent) -> bool``.
* ``register_spawn_handler(fn)``: ``fn(agent)`` runs after every spawn.
* First person (API 2): ``first_person_parts`` adds the agent's own
  view-model arms and sleeves (bound to its armature, role FIRSTPERSON),
  ``remove_first_person`` takes them off again. Third-person spawns never
  have them. While the agent's own gloves are hidden (cs.weapon gloves
  worn), the glove faces of the first-person arm are masked out; the worn
  gloves and the bare fingers of fingerless gloves are parts with
  ``cs_agent_default_gloves`` False and belong to the first-person view
  as well.
* Every spawned root carries ``cs_agent_bone_heuristic``: the glTF
  ``bone_heuristic`` it was imported with (BLENDER, TEMPERANCE or
  FORTUNE). Clips for it must be imported the same way.

Nothing here imports bpy at module level beyond what Blender provides, and
no function raises for objects that are not agents (they return None /
empty results instead).
"""

import bpy

from . import utils
from .library import gltf, rig

API_VERSION = 2   # 2: first_person_parts, remove_first_person

PROVIDER_KINDS = ("gloves", "animation")
_providers = {kind: [] for kind in PROVIDER_KINDS}
_spawn_handlers = []


# ---------------------------------------------------------------------------
# Agents and parts
# ---------------------------------------------------------------------------

def agents(scene=None):
    """Agent roots (armature objects) in ``scene`` (default: current)."""
    scene = scene or bpy.context.scene
    return [o for o in scene.objects if utils.is_agent(o)]


def agent_root(obj):
    """Agent an object belongs to, or None."""
    return utils.agent_root(obj)


def is_agent(obj):
    return utils.is_agent(obj)


def team(agent):
    """'CT', 'T' or '' (from the catalog, else the model name)."""
    from .library import catalog as C
    from .ops.spawn import agent_of
    entry = agent_of(agent)
    if entry is not None:
        return entry.team
    return C.team_from_text(agent.get(utils.PROP_MODEL, "")) if agent else ""


def parts(agent, role=None):
    """Mesh parts; ``role`` one of 'BODY', 'GLOVES', 'DEFUSEKIT'."""
    return utils.agent_parts(agent, role) if utils.is_agent(agent) else []


def glove_objects(agent):
    return parts(agent, gltf.ROLE_GLOVES)


def worn_gloves(agent):
    """Glove objects from cs.weapon on the agent (cs.weapon objects: skin,
    pattern and float through cs.weapon's API)."""
    from .ops import gloves
    return gloves.custom_gloves(agent) if utils.is_agent(agent) else []


def wear_gloves(agent, skin_id, seed=0, wear=0.01, context=None):
    """Put a cs.weapon glove skin (``"sporty_gloves:10037"``) on the agent,
    bound to its armature. Returns the glove object or None (cs.weapon
    missing, no skeleton for the gloves, agent without armature)."""
    from .ops import gloves
    if not utils.is_agent(agent):
        return None
    try:
        glove, _warnings = gloves.apply_gloves(context or bpy.context, agent, skin_id, seed, wear)
    except RuntimeError as exc:
        utils.log.warning("cs.agent: %s", exc)
        return None
    return glove


def first_person_parts(agent, create=True, context=None):
    """The agent's first-person meshes (arms, sleeves), created from its
    model when ``create`` and missing. [] for non-agents, models without
    first-person parts or when the model file is gone."""
    from .ops import spawn
    if not utils.is_agent(agent) or agent.type != "ARMATURE":
        return []
    try:
        return spawn.first_person_parts(context or bpy.context, agent, create)
    except RuntimeError as exc:
        utils.log.warning("cs.agent: %s", exc)
        return []


def remove_first_person(agent):
    """Remove the first-person meshes again. Returns how many."""
    from .ops import spawn
    return spawn.remove_first_person(agent) if utils.is_agent(agent) else 0


def remove_gloves(agent):
    """Remove the cs.weapon gloves and show the agent's own again."""
    from .ops import gloves
    if utils.is_agent(agent):
        gloves.remove_gloves(agent)


def set_default_gloves_visible(agent, visible):
    if utils.is_agent(agent):
        agent.cs_agent.show_gloves = bool(visible)


# ---------------------------------------------------------------------------
# Rig
# ---------------------------------------------------------------------------

def armature(agent):
    """The armature object of an agent (its root), or None for unrigged models."""
    return agent if utils.is_agent(agent) and agent.type == "ARMATURE" else None


def bone_map(agent):
    arm = armature(agent)
    return rig.bone_map([b.name for b in arm.data.bones]) if arm else {}


def bone(agent, canonical):
    """Name of the bone for a canonical name ('hand_r', 'head', ...) or None."""
    return bone_map(agent).get(canonical)


def hand_bones(agent):
    """{'L': bone name, 'R': bone name} (missing sides left out)."""
    bm = bone_map(agent)
    return {side: bm[key] for side, key in (("L", "hand_l"), ("R", "hand_r")) if key in bm}


def rest_pose(agent):
    """Clear all pose transforms (back to the bind pose)."""
    arm = armature(agent)
    if arm is None:
        return
    for pb in arm.pose.bones:
        pb.location = (0.0, 0.0, 0.0)
        pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
        pb.rotation_euler = (0.0, 0.0, 0.0)
        pb.scale = (1.0, 1.0, 1.0)


def bind_mesh(agent, obj, role=gltf.ROLE_GLOVES):
    """Skin ``obj`` (a mesh with vertex groups named like CS2 bones) to the
    agent's armature: parent without moving it and point an Armature
    modifier at the agent. Returns True on success."""
    arm = armature(agent)
    if arm is None or obj is None or obj.type != "MESH":
        return False
    world = obj.matrix_world.copy()
    obj.parent = arm
    obj.parent_type = "OBJECT"
    obj.matrix_parent_inverse = arm.matrix_world.inverted()
    obj.matrix_world = world
    mod = next((m for m in obj.modifiers if m.type == "ARMATURE"), None)
    if mod is None:
        mod = obj.modifiers.new("Armature", "ARMATURE")
    mod.object = arm
    obj[utils.PROP_PART] = role
    return True


def attach_to_bone(agent, obj, canonical):
    """Parent a rigid object to a bone, keeping its world transform."""
    arm = armature(agent)
    name = bone(agent, canonical)
    if arm is None or name is None or obj is None:
        return False
    world = obj.matrix_world.copy()
    obj.parent = arm
    obj.parent_type = "BONE"
    obj.parent_bone = name
    obj.matrix_world = world
    return True


# ---------------------------------------------------------------------------
# Providers and handlers
# ---------------------------------------------------------------------------

def register_provider(kind, provider):
    if kind not in _providers:
        raise ValueError(f"unknown provider kind {kind!r}, expected one of {PROVIDER_KINDS}")
    if provider not in _providers[kind]:
        _providers[kind].append(provider)


def unregister_provider(kind, provider):
    if provider in _providers.get(kind, ()):
        _providers[kind].remove(provider)


def providers(kind, agent=None):
    out = []
    for p in _providers.get(kind, ()):
        poll = getattr(p, "poll", None)
        try:
            if agent is None or poll is None or poll(agent):
                out.append(p)
        except Exception as exc:  # a broken partner must not break the panel
            utils.log.warning("cs.agent: provider %r failed: %s", p, exc)
    return out


def register_spawn_handler(fn):
    if fn not in _spawn_handlers:
        _spawn_handlers.append(fn)


def unregister_spawn_handler(fn):
    if fn in _spawn_handlers:
        _spawn_handlers.remove(fn)


def notify_spawned(agent):
    for fn in list(_spawn_handlers):
        try:
            fn(agent)
        except Exception as exc:
            utils.log.warning("cs.agent: spawn handler %r failed: %s", fn, exc)
