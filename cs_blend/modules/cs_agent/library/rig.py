# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright (c) 2026 ed3n
"""CS2 agent skeleton: canonical bone names, pure Python.

All CS2 agents share one skeleton (94 bones in a Source2Viewer export:
``root_motion``, ``pelvis``, ``spine_0..3``, ``neck_0``, ``head_0``,
``clavicle_L``, ``arm_upper_L``, ``arm_lower_L``, ``hand_L``, fingers,
twist and jiggle bones, ...). Other models may spell the names
differently, so partner add-ons (cs.anim, cs.weapon) go through the
canonical map below instead of hard-coding bone names.
"""

import re

# Canonical name -> candidate names (compared case-insensitively, without
# separators). The first CS2 name is what Source2Viewer writes.
CANONICAL = {
    "root": ("root_motion", "root"),
    "pelvis": ("pelvis", "hips", "hip"),
    "spine_0": ("spine_0", "spine"),
    "spine_1": ("spine_1", "spine1"),
    "spine_2": ("spine_2", "spine2", "chest"),
    "spine_3": ("spine_3", "spine3", "upperchest"),
    "neck": ("neck_0", "neck"),
    "head": ("head_0", "head"),
    "clavicle_l": ("clavicle_L", "shoulder_l", "leftshoulder"),
    "upper_arm_l": ("arm_upper_L", "upperarm_l", "leftarm"),
    "lower_arm_l": ("arm_lower_L", "forearm_l", "leftforearm"),
    "hand_l": ("hand_L", "lefthand"),
    "clavicle_r": ("clavicle_R", "shoulder_r", "rightshoulder"),
    "upper_arm_r": ("arm_upper_R", "upperarm_r", "rightarm"),
    "lower_arm_r": ("arm_lower_R", "forearm_r", "rightforearm"),
    "hand_r": ("hand_R", "righthand"),
    "upper_leg_l": ("leg_upper_L", "thigh_l", "leftupleg"),
    "lower_leg_l": ("leg_lower_L", "calf_l", "leftleg"),
    "foot_l": ("ankle_L", "foot_l", "leftfoot"),
    "toe_l": ("ball_L", "toe_l", "lefttoebase"),
    "upper_leg_r": ("leg_upper_R", "thigh_r", "rightupleg"),
    "lower_leg_r": ("leg_lower_R", "calf_r", "rightleg"),
    "foot_r": ("ankle_R", "foot_r", "rightfoot"),
    "toe_r": ("ball_R", "toe_r", "righttoebase"),
    "weapon": ("wpn", "weapon"),
}

# Bones a glove model is attached to / follows (cs.weapon).
HAND_BONES = ("hand_l", "hand_r")


def _key(name):
    return re.sub(r"[^a-z0-9]", "", name.lower())


def bone_map(names):
    """{canonical name: actual bone name} for the bones that exist."""
    lookup = {}
    for name in names:
        lookup.setdefault(_key(name), name)
    out = {}
    for canonical, candidates in CANONICAL.items():
        for cand in candidates:
            hit = lookup.get(_key(cand))
            if hit is not None:
                out[canonical] = hit
                break
    return out


def is_cs2_skeleton(names):
    """True if the bone names look like the CS2 agent skeleton."""
    keys = {_key(n) for n in names}
    return {"pelvis", "spine0", "head0", "handl", "handr"} <= keys
