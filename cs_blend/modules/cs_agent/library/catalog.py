# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright (c) 2026 ed3n
"""Agent and patch catalog: loading libraries and searching them. Pure
Python (no bpy), shared with tools/export_cs2_agents.py.

A library is a folder with a ``catalog.json`` (written by
tools/export_cs2_agents.py)::

    {
      "version": 1,
      "s2v_version": "21.1.7798+942df5b",
      "agents": [{
        "id": "cs2_5601_ctm_sas_variantf", "def_index": 5601,
        "name": "B Squadron Officer", "faction": "SAS",
        "team": "CT", "collection": "Shattered Web Agents",
        "rarity": "rare", "model": "agents/models/ctm_sas/ctm_sas_variantf.glb",
        "icon": "icons/customplayer_ctm_sas_variantf.png",
        "patchable": true, "tags": ["customplayer_ctm_sas_variantf"],
        "textures": {"patch_backing_ukmtp_psd_390e66ef": "patches/default/...png"}
      }],
      "patches": [{
        "id": "cs2_4550_patch_banana", "def_index": 4550,
        "name": "Crazy Banana", "collection": "CS:GO Patch Pack",
        "rarity": "mythical", "image": "patches/case01/patch_banana.png",
        "icon": "icons/patch_banana.png", "tags": ["patch_banana"]
      }],
      "special_shaders": {"rain": {"droplets": "game/materials/dev/water_droplets.png"},
                          "frost": {"frost": "game/materials/dev/frost.png"}}
    }

Paths are relative to the catalog file. Loose models are listed too:
``<user folder>/<Collection>/*.glb`` (team guessed from the file name,
``ctm_*`` = CT, ``tm_*`` = T) and loose patch images in
``<user folder>/patches/`` (first-level sub-folders = patch collections).
"""

import json
import os
import re
from dataclasses import dataclass, field

CATALOG_FILE = "catalog.json"
MODEL_EXTENSIONS = (".glb", ".gltf")
IMAGE_EXTENSIONS = (".png", ".tga", ".jpg", ".jpeg", ".webp")
PATCH_FOLDER = "patches"
DEFAULT_COLLECTION = "User"
DEFAULT_PATCH_COLLECTION = "User Patches"

# Source2Viewer before 21.1 writes an empty roughness channel (ORM green)
# for about one in ten agent materials: they render like glass.
MIN_S2V = (21, 1)


def s2v_tuple(version):
    """'21.1.7798+942df5b' -> (21, 1, 7798); () if not parseable."""
    match = re.match(r"\s*(\d+(?:\.\d+)*)", version or "")
    return tuple(int(p) for p in match.group(1).split(".")) if match else ()


def s2v_ok(version):
    v = s2v_tuple(version)
    return bool(v) and v >= MIN_S2V


SOURCE_BUNDLED = "BUNDLED"  # full library baked into a personal build
SOURCE_USER = "USER"

TEAM_CT = "CT"
TEAM_T = "T"
TEAMS = (
    (TEAM_CT, "Counter-Terrorist"),
    (TEAM_T, "Terrorist"),
)
TEAM_LABELS = dict(TEAMS)

# (id, label) in CS2 order. Agents use the "character" rarity names.
RARITIES = (
    ("common", "Default"),  # default agents (not tradable)
    ("rare", "Distinguished"),
    ("mythical", "Exceptional"),
    ("legendary", "Superior"),
    ("ancient", "Master"),
)
RARITY_LABELS = dict(RARITIES)
RARITY_ORDER = {r[0]: i for i, r in enumerate(RARITIES)}
# Patches use the regular item rarity names.
PATCH_RARITY_LABELS = {
    "common": "Base Grade", "uncommon": "Industrial Grade", "rare": "High Grade",
    "mythical": "Remarkable", "legendary": "Exotic", "ancient": "Extraordinary",
}


def rarity_label(rarity):
    return RARITY_LABELS.get(rarity, rarity.title() if rarity else "Default")


def make_id(*parts):
    """Stable, filesystem-safe id from arbitrary strings."""
    text = "_".join(str(p) for p in parts if p not in ("", None))
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_") or "agent"


def pretty_name(stem):
    """'tm_phoenix_varianth' -> 'Tm Phoenix Varianth'."""
    words = [w for w in re.split(r"[_\-\s]+", stem) if w]
    return " ".join(w[:1].upper() + w[1:] for w in words) or stem


def team_from_text(text):
    """CT / T from a model path or item name ('ctm_sas', 'tm_leet',
    'customplayer_ctm_fbi'); '' if unknown."""
    base = os.path.basename(text.replace("\\", "/")).lower()
    base = base.replace("customplayer_", "")
    if base.startswith(("ctm_", "ct_")):
        return TEAM_CT
    if base.startswith(("tm_", "t_")):
        return TEAM_T
    return ""


def _abspath(base_dir, path):
    if not path:
        return ""
    path = path.replace("\\", "/")
    return os.path.normpath(path if os.path.isabs(path) else os.path.join(base_dir, path))


@dataclass
class Agent:
    id: str
    name: str
    team: str = ""                 # "CT", "T" or ""
    faction: str = ""
    collection: str = DEFAULT_COLLECTION
    rarity: str = ""
    model: str = ""                # absolute path to .glb/.gltf
    icon: str = ""                 # absolute path to a preview image
    def_index: int = 0
    patchable: bool = False        # the game allows patches on this agent
    textures: dict = field(default_factory=dict)  # compiled texture name -> PNG (patch backings)
    source: str = SOURCE_USER
    origin: str = ""               # file the entry came from
    tags: tuple = ()

    @property
    def team_label(self):
        return TEAM_LABELS.get(self.team, "Unknown Team")

    @property
    def rarity_label(self):
        return rarity_label(self.rarity)

    @property
    def display_name(self):
        """'Name | Faction' like the game, or just the name."""
        return f"{self.name} | {self.faction}" if self.faction else self.name

    def missing_files(self):
        return [] if self.model and os.path.isfile(self.model) else ["model"]

    def search_text(self):
        return " ".join((self.name, self.faction, self.collection, self.team, self.team_label,
                         self.rarity, self.rarity_label, " ".join(self.tags))).lower()


@dataclass
class Patch:
    id: str
    name: str
    collection: str = DEFAULT_PATCH_COLLECTION
    rarity: str = ""
    image: str = ""                # absolute path, RGBA (alpha = patch shape)
    icon: str = ""                 # preview, falls back to the image
    def_index: int = 0
    source: str = SOURCE_USER
    tags: tuple = ()

    @property
    def rarity_label(self):
        return PATCH_RARITY_LABELS.get(self.rarity, self.rarity.title() if self.rarity else "")

    @property
    def preview(self):
        return self.icon if self.icon and os.path.isfile(self.icon) else self.image

    def search_text(self):
        return " ".join((self.name, self.collection, self.rarity, self.rarity_label,
                         " ".join(self.tags))).lower()


class LoadReport:
    """Collects problems while loading so the UI can show them."""

    def __init__(self):
        self.warnings = []

    def warn(self, msg):
        self.warnings.append(msg)


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------

def _int(value):
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def load_catalog_file(path, source, report):
    """(agents, patches) from one catalog.json."""
    base_dir = os.path.dirname(os.path.abspath(path))
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as exc:
        report.warn(f"{path}: {exc}")
        return [], []
    if data.get("agents") and not s2v_ok(data.get("s2v_version", "")):
        need = ".".join(map(str, MIN_S2V))
        report.warn(f"{path}: exported with Source2Viewer older than {need}, some agents look glossy "
                    f"(missing roughness). Run tools/export_cs2_agents.py again.")
    agents, patches = [], []
    for i, entry in enumerate(data.get("agents") or []):
        model = entry.get("model", "")
        name = entry.get("name") or pretty_name(os.path.splitext(os.path.basename(model))[0])
        if not model:
            report.warn(f"{path}: agent #{i} ({name}) has no model")
            continue
        team = (entry.get("team") or team_from_text(model)).upper()
        agents.append(Agent(
            id=entry.get("id") or make_id(source, model),
            name=name,
            team=team if team in TEAM_LABELS else "",
            faction=entry.get("faction", ""),
            collection=entry.get("collection") or DEFAULT_COLLECTION,
            rarity=(entry.get("rarity") or "").lower(),
            model=_abspath(base_dir, model),
            icon=_abspath(base_dir, entry.get("icon", "")),
            def_index=_int(entry.get("def_index")),
            patchable=bool(entry.get("patchable", False)),
            textures={k: _abspath(base_dir, v) for k, v in (entry.get("textures") or {}).items() if v},
            source=source,
            origin=path,
            tags=tuple(t for t in entry.get("tags") or () if t),
        ))
    for i, entry in enumerate(data.get("patches") or []):
        image = entry.get("image", "")
        if not image:
            report.warn(f"{path}: patch #{i} has no image")
            continue
        patches.append(Patch(
            id=entry.get("id") or make_id(source, "patch", image),
            name=entry.get("name") or pretty_name(os.path.splitext(os.path.basename(image))[0]),
            collection=entry.get("collection") or DEFAULT_PATCH_COLLECTION,
            rarity=(entry.get("rarity") or "").lower(),
            image=_abspath(base_dir, image),
            icon=_abspath(base_dir, entry.get("icon", "")),
            def_index=_int(entry.get("def_index")),
            source=source,
            tags=tuple(t for t in entry.get("tags") or () if t),
        ))
    return agents, patches


def _find_icon(folder, stem):
    for candidate in (stem + "_icon.png", stem + "_png.png", stem + ".png"):
        for path in (os.path.join(folder, "icons", candidate), os.path.join(folder, candidate)):
            if os.path.isfile(path):
                return path
    return ""


def _listdir(path):
    try:
        return sorted(os.listdir(path))
    except OSError:
        return []


def scan_loose_models(root, source, known=()):
    """Agents for .glb/.gltf files no catalog lists, in ``root`` and its
    first-level sub-folders (folder name = collection)."""
    known = {os.path.normcase(os.path.abspath(p)) for p in known}
    agents = []
    folders = [(root, DEFAULT_COLLECTION)]
    folders += [(os.path.join(root, d), d) for d in _listdir(root)
                if os.path.isdir(os.path.join(root, d)) and not d.startswith((".", "_"))
                and d.lower() not in (PATCH_FOLDER, "icons")]
    for folder, collection in folders:
        for name in _listdir(folder):
            stem, ext = os.path.splitext(name)
            path = os.path.join(folder, name)
            if ext.lower() not in MODEL_EXTENSIONS or stem.endswith("_physics"):
                continue
            if os.path.normcase(os.path.abspath(path)) in known:
                continue
            agents.append(Agent(
                id=make_id(source, os.path.relpath(path, root)),
                name=pretty_name(stem),
                team=team_from_text(stem),
                collection=collection,
                model=path,
                icon=_find_icon(folder, stem),
                source=source,
                origin=path,
                tags=(stem,),
            ))
    return agents


def scan_loose_patches(root, source, known=()):
    """Patches for images in ``root/patches`` (and its sub-folders) that no
    catalog lists. Any RGBA image works as a custom patch."""
    known = {os.path.normcase(os.path.abspath(p)) for p in known}
    base = os.path.join(root, PATCH_FOLDER)
    if not os.path.isdir(base):
        return []
    patches = []
    folders = [(base, DEFAULT_PATCH_COLLECTION)]
    folders += [(os.path.join(base, d), pretty_name(d)) for d in _listdir(base)
                if os.path.isdir(os.path.join(base, d)) and not d.startswith((".", "_"))]
    for folder, collection in folders:
        for name in _listdir(folder):
            stem, ext = os.path.splitext(name)
            path = os.path.join(folder, name)
            if ext.lower() not in IMAGE_EXTENSIONS or os.path.normcase(os.path.abspath(path)) in known:
                continue
            patches.append(Patch(
                id=make_id(source, "patch", os.path.relpath(path, root)),
                name=pretty_name(stem),
                collection=collection,
                image=path,
                source=source,
                tags=(stem,),
            ))
    return patches


def load_special_shaders(path):
    """{effect: {role: absolute path}} of one catalog.json (existing files only)."""
    base_dir = os.path.dirname(os.path.abspath(path))
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {}
    out = {}
    for effect, files in (data.get("special_shaders") or {}).items():
        if not isinstance(files, dict):
            continue
        for role, rel in files.items():
            full = _abspath(base_dir, rel) if rel else ""
            if full and os.path.isfile(full):
                out.setdefault(effect, {})[role] = full
    return out


def library_catalogs(root):
    """catalog.json files of a library: in the root and first-level sub-folders."""
    if not os.path.isdir(root):
        return []
    catalogs = [os.path.join(root, CATALOG_FILE)]
    catalogs += [os.path.join(root, d, CATALOG_FILE) for d in _listdir(root)
                 if os.path.isdir(os.path.join(root, d))]
    return [c for c in catalogs if os.path.isfile(c)]


def load_library(root, source, report):
    """(agents, patches) of one library folder: catalog.json files in the
    root and first-level sub-folders, then loose files nobody listed."""
    agents, patches = [], []
    if not os.path.isdir(root):
        return agents, patches
    for path in library_catalogs(root):
        a, p = load_catalog_file(path, source, report)
        agents += a
        patches += p
    if source == SOURCE_USER:
        agents += scan_loose_models(root, source, known=[a.model for a in agents])
        patches += scan_loose_patches(root, source, known=[p.image for p in patches])
    return agents, patches


def _matches(words, text):
    return all(w in text for w in words)


class Catalog:
    """All known agents and patches (bundled personal build + user library)."""

    def __init__(self):
        self.agents = []
        self.patches = []
        self._agents = {}
        self._patches = {}
        self.special_shaders = {}  # effect -> {role: absolute path} (rain droplets, frost)
        self.report = LoadReport()

    def load(self, user_dir="", bundled_dir=""):
        self.report = LoadReport()
        agents, patches = [], []
        self.special_shaders = {}
        for root, source in ((bundled_dir, SOURCE_BUNDLED), (user_dir, SOURCE_USER)):
            if root:
                a, p = load_library(root, source, self.report)
                agents += a
                patches += p
                for path in library_catalogs(root):
                    for effect, files in load_special_shaders(path).items():
                        self.special_shaders.setdefault(effect, {}).update(files)
        # Later sources win on id clashes (a user export replaces a bundled entry).
        by_id = {a.id: a for a in agents}
        self.agents = sorted(by_id.values(), key=lambda a: (
            {TEAM_CT: 0, TEAM_T: 1}.get(a.team, 2), a.faction.lower(),
            RARITY_ORDER.get(a.rarity, -1), a.name.lower()))
        self._agents = {a.id: a for a in self.agents}
        by_id = {p.id: p for p in patches}
        self.patches = sorted(by_id.values(), key=lambda p: (p.collection.lower(), p.name.lower()))
        self._patches = {p.id: p for p in self.patches}
        return self

    def get(self, agent_id):
        return self._agents.get(agent_id)

    def get_patch(self, patch_id):
        return self._patches.get(patch_id)

    def collections(self):
        return sorted({a.collection for a in self.agents}, key=str.lower)

    def patch_collections(self):
        return sorted({p.collection for p in self.patches}, key=str.lower)

    def filter(self, search="", team="", collection=""):
        """Agents matching all criteria. ``search`` is split into words that
        must all appear in name, faction, collection, team, rarity or tags."""
        words = search.lower().split()
        for agent in self.agents:
            if team and agent.team != team:
                continue
            if collection and agent.collection != collection:
                continue
            if words and not _matches(words, agent.search_text()):
                continue
            yield agent

    def filter_patches(self, search="", collection=""):
        words = search.lower().split()
        for patch in self.patches:
            if collection and patch.collection != collection:
                continue
            if words and not _matches(words, patch.search_text()):
                continue
            yield patch
