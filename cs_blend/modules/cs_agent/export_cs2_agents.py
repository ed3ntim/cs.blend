# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright (c) 2026 ed3n
"""Export all CS2 agents (CT and T) and patches from your own game
installation into a cs.agent library (catalog.json + rigged glTF models
+ textures + inventory images), using Source2Viewer-CLI.

    python tools/export_cs2_agents.py --out D:/cs2_agents --download-s2v
    python tools/export_cs2_agents.py --out D:/cs2_agents --s2v C:/tools/Source2Viewer-CLI.exe

Then either point the add-on's "Agent Library Folder" at --out, or build a
personal add-on zip with everything included:

    python tools/build_zip.py --with-agents D:/cs2_agents

What it does:
1. reads the agent items from scripts/items/items_game.txt (``model_player``
   under agents/models/, names and factions from the localization, team
   from ``used_by_classes``, collections from ``item_sets``, rarity) and the
   patch kits (``sticker_kits`` with ``patch_material``),
2. exports every agent model as .glb with skeleton and materials
   (``--gltf_export_animations`` with an empty animation list is what makes
   Source2Viewer write the skin; the CS2 material lands in the glTF extras),
3. exports the patch backing textures the body materials reference and
   the eye textures (iris, eye mask) the glTF export leaves out,
4. exports the patch images (decompiled patch materials -> ``g_tPatch0``),
5. exports the inventory images as previews and writes catalog.json.

Requirements: CS2 installed via Steam, Source2Viewer-CLI
(https://github.com/ValveResourceFormat/ValveResourceFormat/releases,
asset "cli-windows-x64.zip"; --download-s2v fetches it). Python 3.9+, no
other packages. A full export is about 2 GB and takes several minutes;
after a CS2 update simply run it again.

The models and textures are Valve's copyrighted game assets: export them
for your own use only and do not redistribute them.
"""

import argparse
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
import types
import urllib.request
import zipfile

LIB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "library")

# shortcut: pinned, 21.2 dropped the "Compiled Textures" block of decompiled materials
# (libraries without textures); raise it once a newer version is tested with all exporters.
S2V_VERSION = (21, 1)
S2V_RELEASE = "https://api.github.com/repos/ValveResourceFormat/ValveResourceFormat/releases/tags/21.1"
S2V_ASSET = "cli-windows-x64.zip"
S2V_NAMES = ("Source2Viewer-CLI.exe", "Source2Viewer-CLI")

ITEMS_GAME = "scripts/items/items_game.txt"
ICON_ROOT = "panorama/images/"
GAME_DIR = "game"   # Source2Viewer output tree inside the library
RAW_DIR = "_raw"    # metadata and decompiled materials (deleted afterwards)
BATCH = 80          # file filters per Source2Viewer call (Windows command line limit)
NO_ANIMATIONS = "__cs_agent_none__"  # animation filter that matches nothing

GLTF_FLAGS = ("--gltf_export_format", "glb", "--gltf_export_materials", "--gltf_textures_adapt",
              "--gltf_export_animations", "--gltf_animation_list", NO_ANIMATIONS)

AGENT_PREFIXES = ("customplayer",)
DEFAULT_COLLECTION = "Default Agents"
PATCH_COLLECTION = "Patches"
RARITIES = ("common", "uncommon", "rare", "mythical", "legendary", "ancient")

# Special shaders of the character shader (cs_agent/nodes/special_shader.py):
# effect -> {role: texture}. Rain (de_train): droplet normal xy, phase, mask.
# Frost (de_cbble): noise, crystal normal xy, sparkle mask.
SPECIAL_SHADERS = {"rain": {"droplets": "materials/dev/water_droplets.vtex"},
                   "frost": {"frost": "materials/dev/frost.vtex"}}


# ---------------------------------------------------------------------------
# Library modules (loaded without bpy / the add-on package __init__)
# ---------------------------------------------------------------------------

def _load_library():
    """Import cs_agent/library/{catalog,gltf,patches}.py as a stand-alone
    package so the shared code runs outside Blender."""
    pkg = types.ModuleType("calib")
    pkg.__path__ = [LIB_DIR]
    sys.modules["calib"] = pkg
    mods = {}
    for name in ("catalog", "gltf", "patches"):
        spec = importlib.util.spec_from_file_location(f"calib.{name}", os.path.join(LIB_DIR, f"{name}.py"))
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
        mods[name] = mod
    return mods["catalog"], mods["gltf"], mods["patches"]


C, G, P = _load_library()


# ---------------------------------------------------------------------------
# Locating CS2 and Source2Viewer
# ---------------------------------------------------------------------------

def _steam_roots():
    roots = []
    if sys.platform == "win32":
        try:
            import winreg
            for hive, key in ((winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam"),
                              (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam")):
                try:
                    with winreg.OpenKey(hive, key) as k:
                        for value in ("SteamPath", "InstallPath"):
                            try:
                                roots.append(winreg.QueryValueEx(k, value)[0])
                            except OSError:
                                pass
                except OSError:
                    pass
        except ImportError:
            pass
        roots += [r"C:\Program Files (x86)\Steam", r"C:\Program Files\Steam"]
    else:
        home = os.path.expanduser("~")
        roots += [os.path.join(home, ".steam", "steam"), os.path.join(home, ".local", "share", "Steam"),
                  os.path.join(home, "Library", "Application Support", "Steam")]
    return [os.path.normpath(r) for r in roots if r and os.path.isdir(r)]


def find_cs2(explicit=""):
    """Path to game/csgo (the folder holding pak01_dir.vpk)."""
    candidates = []
    if explicit:
        candidates += [explicit, os.path.join(explicit, "game", "csgo")]
    for steam in _steam_roots():
        libraries = [steam]
        vdf = os.path.join(steam, "steamapps", "libraryfolders.vdf")
        if os.path.isfile(vdf):
            with open(vdf, encoding="utf-8", errors="replace") as fh:
                libraries += [p.replace("\\\\", "\\") for p in re.findall(r'"path"\s+"([^"]+)"', fh.read())]
        for lib in libraries:
            candidates.append(os.path.join(lib, "steamapps", "common", "Counter-Strike Global Offensive",
                                           "game", "csgo"))
    for c in candidates:
        if os.path.isfile(os.path.join(c, "pak01_dir.vpk")):
            return os.path.normpath(c)
    raise SystemExit("CS2 not found. Pass --cs2 <...>/Counter-Strike Global Offensive")


def download_s2v(dest):
    print("downloading Source2Viewer-CLI ...")
    req = urllib.request.Request(S2V_RELEASE, headers={"Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        release = json.load(resp)
    asset = next((a for a in release.get("assets", []) if a["name"] == S2V_ASSET), None)
    if asset is None:
        raise SystemExit(f"release {release.get('tag_name')} has no {S2V_ASSET}")
    os.makedirs(dest, exist_ok=True)
    zpath = os.path.join(dest, S2V_ASSET)
    urllib.request.urlretrieve(asset["browser_download_url"], zpath)
    with zipfile.ZipFile(zpath) as zf:
        zf.extractall(dest)
    print(f"Source2Viewer-CLI {release.get('tag_name')} -> {dest}")


def s2v_too_new(exe):
    """Newer than the version the export was tested with. Unknown counts as usable."""
    try:
        text = subprocess.run([exe, "--version"], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=60).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    match = re.search(r"Version:\s*(\d+)\.(\d+)", text)
    return bool(match) and (int(match[1]), int(match[2])) > S2V_VERSION


def find_s2v(explicit, tools_dir, download):
    candidates = [explicit] if explicit else []
    candidates += [os.path.join(tools_dir, n) for n in S2V_NAMES]
    candidates += [shutil.which(n) or "" for n in S2V_NAMES]
    for c in candidates:
        if c and os.path.isfile(c) and not s2v_too_new(c):
            return c
    if download:
        download_s2v(tools_dir)
        return find_s2v("", tools_dir, False)
    raise SystemExit("Source2Viewer-CLI 21.1 not found. Pass --s2v <path> or use --download-s2v")


def s2v_version(exe):
    """'21.1.7798+942df5b' from ``Source2Viewer-CLI --version`` ('' if unknown)."""
    try:
        text = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=60).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
    match = re.search(r"Version:\s*(\S+)", text)
    return match.group(1) if match else ""


def check_s2v(exe):
    """Version of ``exe``; exits if it is older than C.MIN_S2V (older
    versions write an empty roughness channel for many agent materials)."""
    version = s2v_version(exe)
    if not C.s2v_ok(version):
        need = ".".join(map(str, C.MIN_S2V))
        raise SystemExit(f"Source2Viewer-CLI {version or '(unknown version)'} is too old, need {need} or "
                         f"newer (older versions lose the roughness of many agent materials). "
                         f"Use --download-s2v or pass a newer --s2v.")
    return version


def run_s2v(exe, vpk, out, filters, extensions=None, decompile=True, threads=8, extra=()):
    """Run Source2Viewer-CLI over ``filters`` (VPK paths) in batches."""
    filters = sorted(set(filters))
    if not filters:
        return
    started, written = time.time(), 0
    for i in range(0, len(filters), BATCH):
        batch = filters[i:i + BATCH]
        if len(batch) == 1:
            # A single file filter makes Source2Viewer write to ``out`` as a
            # file instead of below it as a folder.
            batch = batch * 2
        cmd = [exe, "-i", vpk, "-o", out, "-f", ",".join(batch), "--threads", str(threads)]
        if extensions:
            cmd += ["-e", extensions]
        if decompile:
            cmd.append("-d")
        cmd += list(extra)
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                encoding="utf-8", errors="replace")
        for line in proc.stdout:
            if "Dump written" in line:
                written += 1
            elif re.search(r"\berror\b|exception", line, re.I) and "matched no animations" not in line:
                print("  " + line.rstrip())
        if proc.wait() != 0:
            raise SystemExit(f"Source2Viewer-CLI failed (exit {proc.returncode})")
    print(f"  done: {written} files in {time.time() - started:.0f}s")


# ---------------------------------------------------------------------------
# KeyValues (items_game.txt, localization, decompiled .vmat)
# ---------------------------------------------------------------------------

_KV_TOKEN = re.compile(r'"((?:[^"\\]|\\.)*)"|([{}])|//[^\n]*|([^\s{}"]+)')


def parse_kv(text):
    """Parse KeyValues1 into nested lists of (key, value) pairs; values are
    strings or lists. Keeps duplicate keys."""
    stack = [[]]
    key = None
    for m in _KV_TOKEN.finditer(text):
        quoted, brace, bare = m.groups()
        if brace == "{":
            block = []
            stack[-1].append((key, block))
            stack.append(block)
            key = None
        elif brace == "}":
            if len(stack) > 1:
                stack.pop()
            key = None
        elif quoted is not None or bare is not None:
            tok = quoted if quoted is not None else bare
            if key is None:
                key = tok
            else:
                stack[-1].append((key, tok))
                key = None
    return stack[0]


def find_blocks(pairs, name):
    for key, value in pairs:
        if isinstance(value, list):
            if key and key.lower() == name:
                yield value
            else:
                yield from find_blocks(value, name)


def to_dict(block):
    """Nested KV list -> dict (first key wins)."""
    out = {}
    for key, value in block:
        if key is not None and key not in out:
            out[key] = to_dict(value) if isinstance(value, list) else value
    return out


def load_tokens(path):
    """Localization tokens, lower-cased keys."""
    with open(path, encoding="utf-8-sig", errors="replace") as fh:
        data = parse_kv(fh.read())
    tokens = {}
    for block in find_blocks(data, "tokens"):
        for key, value in block:
            if isinstance(value, str) and key:
                tokens.setdefault(key.lower(), value)
    return tokens


def token(tokens, ref):
    return tokens.get(str(ref or "").lstrip("#").lower(), "")


def load_items(text):
    """Parsed items_game: (agents by def index, item sets, patch kits,
    patch name -> pack)."""
    data = parse_kv(text)
    items = {}
    for block in find_blocks(data, "items"):
        for def_index, fields in block:
            if isinstance(fields, list):
                items[def_index] = to_dict(fields)
    agents = {k: e for k, e in items.items()
              if str(e.get("model_player", "")).replace("\\", "/").startswith("agents/models/")
              and str(e.get("name", "")).startswith(AGENT_PREFIXES)}
    sets = {}
    for block in find_blocks(data, "item_sets"):
        for set_id, fields in block:
            if isinstance(fields, list):
                sets[set_id] = to_dict(fields)
    kits = {}
    for block in find_blocks(data, "sticker_kits"):
        for def_index, fields in block:
            if isinstance(fields, list):
                entry = to_dict(fields)
                if entry.get("patch_material"):
                    kits[def_index] = entry
    packs = {}
    pack_re = re.compile(r"^(crate_patch_pack\w*?)_(%s)$" % "|".join(RARITIES))
    item_re = re.compile(r"^\[([^\]]+)\]patch$")
    for block in find_blocks(data, "client_loot_lists"):
        for list_name, entries in block:
            m = pack_re.match(list_name or "")
            if not m or not isinstance(entries, list):
                continue
            for key, _value in entries:
                im = item_re.match(key or "")
                if im:
                    packs.setdefault(im.group(1), m.group(1))
    return agents, sets, kits, packs


def parse_vmat_compiled(path):
    """Compiled texture paths of a decompiled .vmat ({param: vtex})."""
    with open(path, encoding="utf-8", errors="replace") as fh:
        data = parse_kv(fh.read())
    for block in find_blocks(data, "compiled textures"):
        return {k: v for k, v in block if isinstance(v, str)}
    return {}


# ---------------------------------------------------------------------------
# Agents and patches
# ---------------------------------------------------------------------------

def model_vpk(entry):
    return entry["model_player"].replace("\\", "/")


def vpk_to_out(root, vpk_path, ext):
    """<root>/<vpk path without compiled extension><ext>"""
    stem = vpk_path.replace("\\", "/")
    for suffix in ("_c", ".vmdl", ".vmat", ".vtex"):
        if stem.endswith(suffix):
            stem = stem[: -len(suffix)]
    return os.path.join(root, *stem.split("/")) + ext


def icon_vpk(image_inventory):
    return ICON_ROOT + image_inventory.replace("\\", "/") + "_png.vtex_c"


def split_name(full):
    """'Ground Rebel  | Elite Crew' -> ('Ground Rebel', 'Elite Crew')."""
    if "|" in full:
        name, faction = full.split("|", 1)
        return name.strip(), faction.strip()
    return full.strip(), ""


def agent_team(entry):
    classes = entry.get("used_by_classes") or {}
    if "counter-terrorists" in classes and "terrorists" not in classes:
        return C.TEAM_CT
    if "terrorists" in classes and "counter-terrorists" not in classes:
        return C.TEAM_T
    return C.team_from_text(model_vpk(entry))


def agent_entries(agents):
    """Agents to export: every tradable agent, plus one default agent per
    model that no other entry uses. Sorted by def index."""
    out, seen_models = [], set()
    ordered = sorted(agents.items(), key=lambda kv: int(kv[0]) if str(kv[0]).isdigit() else 0)
    tradable = [(k, e) for k, e in ordered if e.get("prefab") != "customplayer"]
    defaults = [(k, e) for k, e in ordered if e.get("prefab") == "customplayer"]
    for k, e in tradable + defaults:
        model = model_vpk(e).lower()
        if model in seen_models:
            continue
        seen_models.add(model)
        out.append((k, e))
    return sorted(out, key=lambda kv: int(kv[0]) if str(kv[0]).isdigit() else 0)


def variant_label(variant):
    """'varianta' -> 'Variant A', 'var1' -> 'Variant 1', 'heavy' -> 'Heavy'."""
    m = re.match(r"^var(?:iant)?_?([a-z0-9]+)$", variant, re.I)
    if m:
        return f"Variant {m.group(1).upper()}"
    return C.pretty_name(variant)


def describe_agents(entries, tokens, sets):
    """{def index: (name, faction, collection)}."""
    set_of = {}
    for set_id, s in sets.items():
        name = token(tokens, s.get("name")) or C.pretty_name(set_id)
        for item_name in (s.get("items") or {}):
            set_of.setdefault(item_name, name)
    # Faction per model folder, taken from the tradable agents.
    folder_faction = {}
    for _k, e in entries:
        _n, faction = split_name(token(tokens, e.get("item_name")))
        if faction and e.get("prefab") != "customplayer":
            folder_faction.setdefault(model_vpk(e).split("/")[2], faction)
    out = {}
    for k, e in entries:
        name, faction = split_name(token(tokens, e.get("item_name")) or C.pretty_name(e.get("name", "")))
        folder = model_vpk(e).split("/")[2] if model_vpk(e).count("/") >= 3 else ""
        if e.get("prefab") == "customplayer":
            faction = faction or folder_faction.get(folder, C.pretty_name(folder.split("_", 1)[-1]))
            stem = os.path.splitext(os.path.basename(model_vpk(e)))[0]
            variant = stem[len(folder):].strip("_")
            if variant:
                name = f"{name} ({variant_label(variant)})"
            collection = DEFAULT_COLLECTION
        else:
            collection = set_of.get(e.get("name", ""), "") or faction or "Agents"
        out[k] = (name, faction, collection)
    return out


def patch_entries(kits, tokens, packs):
    """[(def index, kit, name, collection)] sorted by def index."""
    out = []
    for k, kit in sorted(kits.items(), key=lambda kv: int(kv[0]) if str(kv[0]).isdigit() else 0):
        name = token(tokens, kit.get("item_name")) or C.pretty_name(kit.get("name", ""))
        pack = packs.get(kit.get("name", ""))
        collection = token(tokens, f"CSGO_{pack}") if pack else ""
        out.append((k, kit, name, collection or PATCH_COLLECTION))
    return out


def patch_texture_vtex(raw, kit):
    """Compiled patch image of a patch kit (from its decompiled material)."""
    vmat = vpk_to_out(raw, "patches/" + kit["patch_material"], ".vmat")
    if not os.path.isfile(vmat):
        return ""
    compiled = parse_vmat_compiled(vmat)
    return compiled.get("g_tPatch0") or compiled.get("g_tColor") or ""


def _rel(out, path):
    return os.path.relpath(path, out).replace(os.sep, "/")


def export_special_shaders(exe, vpk, game, threads=1):
    textures = {v + "_c" for files in SPECIAL_SHADERS.values() for v in files.values()}
    run_s2v(exe, vpk, game, textures, extensions="vtex_c", threads=threads)


def special_shader_entries(out, game, warnings):
    """{effect: {role: library path}} of the exported special shader textures."""
    entries = {}
    for effect, files in SPECIAL_SHADERS.items():
        for role, vtex in files.items():
            png = vpk_to_out(game, vtex, ".png")
            if os.path.isfile(png):
                entries.setdefault(effect, {})[role] = _rel(out, png)
            else:
                warnings.append(f"special shader {effect}: {vtex} not exported")
    return entries


def build_catalog(out, game, raw, agents, sets, kits, packs, tokens, s2v=""):
    """Write out/catalog.json. Returns (agents, patches, warnings)."""
    warnings = []
    entries = agent_entries(agents)
    described = describe_agents(entries, tokens, sets)
    agent_rows = []
    for k, e in entries:
        glb = vpk_to_out(game, model_vpk(e), ".glb")
        name, faction, collection = described[k]
        if not os.path.isfile(glb):
            warnings.append(f"{name}: model not exported ({model_vpk(e)})")
            continue
        try:
            data = G.read_json(glb)
        except ValueError as exc:
            warnings.append(f"{name}: {exc}")
            continue
        if not G.has_skin(data):
            warnings.append(f"{name}: no skeleton in the export")
        slots = P.slots_from_gltf(data)
        textures = {}
        vtexs = [v for slot in slots for v in (slot.backing, slot.texture) if v] + G.extra_textures(data)
        for vtex in vtexs:
            png = vpk_to_out(game, vtex, ".png")
            if os.path.isfile(png):
                textures[os.path.splitext(os.path.basename(png))[0]] = _rel(out, png)
        icon = vpk_to_out(game, icon_vpk(e.get("image_inventory", "")), ".png") \
            if e.get("image_inventory") else ""
        agent_rows.append({
            "id": f"cs2_{k}_{C.make_id(e.get('name', ''))}",
            "def_index": int(k) if str(k).isdigit() else 0,
            "name": name,
            "faction": faction,
            "team": agent_team(e),
            "collection": collection,
            "rarity": e.get("item_rarity", "") or ("common" if e.get("prefab") == "customplayer" else ""),
            "model": _rel(out, glb),
            "icon": _rel(out, icon) if icon and os.path.isfile(icon) else "",
            "patchable": bool(slots) and e.get("prefab") != "customplayer",
            "textures": textures,
            "tags": [e.get("name", ""), os.path.splitext(os.path.basename(model_vpk(e)))[0]],
        })
    patch_rows = []
    for k, kit, name, collection in patch_entries(kits, tokens, packs):
        vtex = patch_texture_vtex(raw, kit)
        image = vpk_to_out(game, vtex, ".png") if vtex else ""
        icon = vpk_to_out(game, icon_vpk("econ/patches/" + kit["patch_material"]), ".png")
        if not image or not os.path.isfile(image):
            image = icon  # the inventory image is the patch on a transparent background
        if not os.path.isfile(image):
            warnings.append(f"patch {name}: no image")
            continue
        patch_rows.append({
            "id": f"cs2_{k}_{C.make_id(kit.get('name', ''))}",
            "def_index": int(k) if str(k).isdigit() else 0,
            "name": name,
            "collection": collection,
            "rarity": kit.get("item_rarity", ""),
            "image": _rel(out, image),
            "icon": _rel(out, icon) if os.path.isfile(icon) else "",
            "tags": [kit.get("name", "")],
        })
    catalog = {
        "version": 1,
        "generator": "cs.agent tools/export_cs2_agents.py",
        "s2v_version": s2v,
        "note": "Valve game assets exported from a local CS2 install. Personal use only.",
        "agents": agent_rows,
        "patches": patch_rows,
        "special_shaders": special_shader_entries(out, game, warnings),
    }
    with open(os.path.join(out, C.CATALOG_FILE), "w", encoding="utf-8", newline="\n") as fh:
        json.dump(catalog, fh, indent=1, ensure_ascii=False)
    return agent_rows, patch_rows, warnings


def main():
    ap = argparse.ArgumentParser(description="Export CS2 agents and patches into a cs.agent library.")
    ap.add_argument("--out", required=True, help="library folder to create/update")
    ap.add_argument("--cs2", default="", help="CS2 install folder (auto-detected via Steam)")
    ap.add_argument("--s2v", default="", help="path to Source2Viewer-CLI(.exe)")
    ap.add_argument("--download-s2v", action="store_true", help="download Source2Viewer-CLI if not found")
    ap.add_argument("--language", default="english", help="localization for names (default english)")
    ap.add_argument("--threads", type=int, default=max(2, (os.cpu_count() or 4) - 1))
    ap.add_argument("--only", default="", help="comma-separated model name filter, e.g. 'ctm_sas,tm_leet' "
                                               "(for testing)")
    ap.add_argument("--keep-raw", action="store_true", help="keep metadata and materials in <out>/_raw")
    ap.add_argument("--skip-export", action="store_true", help="only rebuild catalog.json (needs --keep-raw on the previous run)")
    ap.add_argument("--special-shaders-only", action="store_true",
                    help="only add the special shader textures (rain, frost) to an existing library")
    args = ap.parse_args()

    out = os.path.abspath(args.out)
    game = os.path.join(out, GAME_DIR)
    if args.special_shaders_only:
        return special_shaders_only(args, out, game)
    raw = os.path.join(out, RAW_DIR)
    os.makedirs(raw, exist_ok=True)
    loc_file = f"resource/csgo_{args.language}.txt"
    items_path = os.path.join(raw, *ITEMS_GAME.split("/"))
    loc_path = os.path.join(raw, *loc_file.split("/"))

    exe = vpk = None
    s2v = ""
    if args.skip_export:  # keep the version the models were exported with
        try:
            with open(os.path.join(out, C.CATALOG_FILE), encoding="utf-8") as fh:
                s2v = json.load(fh).get("s2v_version", "")
        except (OSError, ValueError):
            pass
    else:
        cs2 = find_cs2(args.cs2)
        vpk = os.path.join(cs2, "pak01_dir.vpk")
        exe = find_s2v(args.s2v, os.path.join(out, "_tools"), args.download_s2v)
        s2v = check_s2v(exe)
        print(f"CS2: {cs2}\nSource2Viewer: {exe} ({s2v})")
        print("1/5 metadata")
        run_s2v(exe, vpk, raw, [ITEMS_GAME, loc_file], decompile=False, threads=1)
    if not os.path.isfile(items_path):
        raise SystemExit(f"missing {items_path}: run without --skip-export")
    with open(items_path, encoding="utf-8", errors="replace") as fh:
        agents, sets, kits, packs = load_items(fh.read())
    tokens = load_tokens(loc_path) if os.path.isfile(loc_path) else {}
    if args.only:
        wanted = [w.strip().lower() for w in args.only.split(",") if w.strip()]
        agents = {k: e for k, e in agents.items() if any(w in model_vpk(e).lower() for w in wanted)}
    entries = agent_entries(agents)
    print(f"{len(agents)} agent items, {len(entries)} models, {len(kits)} patches")

    if not args.skip_export:
        models = {model_vpk(e) + "_c" for _k, e in entries}
        print(f"2/5 models ({len(models)}, glTF with skeleton and materials)")
        run_s2v(exe, vpk, game, models, extensions="vmdl_c", threads=args.threads, extra=GLTF_FLAGS)
        backings = set()
        for _k, e in entries:
            glb = vpk_to_out(game, model_vpk(e), ".glb")
            if os.path.isfile(glb):
                data = G.read_json(glb)
                for slot in P.slots_from_gltf(data):
                    backings.update(v + "_c" for v in (slot.backing, slot.texture) if v)
                backings.update(v + "_c" for v in G.extra_textures(data))
        print(f"3/5 patch backings and eye textures ({len(backings)})")
        run_s2v(exe, vpk, game, backings, extensions="vtex_c", threads=args.threads)
        print(f"4/5 patches ({len(kits)})")
        run_s2v(exe, vpk, raw, {f"patches/{k['patch_material']}.vmat_c" for k in kits.values()},
                extensions="vmat_c", threads=args.threads)
        images = {v + "_c" for v in (patch_texture_vtex(raw, k) for k in kits.values()) if v}
        images |= {icon_vpk("econ/patches/" + k["patch_material"]) for k in kits.values()}
        run_s2v(exe, vpk, game, images, extensions="vtex_c", threads=args.threads)
        icons = {icon_vpk(e["image_inventory"]) for _k, e in entries if e.get("image_inventory")}
        print(f"5/5 inventory images ({len(icons)})")
        run_s2v(exe, vpk, game, icons, extensions="vtex_c", threads=args.threads)
        print("   special shader textures (rain, frost)")
        export_special_shaders(exe, vpk, game, threads=1)

    agent_rows, patch_rows, warnings = build_catalog(out, game, raw, agents, sets, kits, packs, tokens, s2v)
    if not args.keep_raw and not args.skip_export:
        shutil.rmtree(raw, ignore_errors=True)

    for w in warnings:
        print("  warning: " + w)
    teams = {}
    for a in agent_rows:
        teams[a["team"] or "?"] = teams.get(a["team"] or "?", 0) + 1
    size = sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(game) for f in fs) \
        if os.path.isdir(game) else 0
    print(f"\n{len(agent_rows)} agents ({', '.join(f'{t}: {n}' for t, n in sorted(teams.items()))}), "
          f"{len(patch_rows)} patches -> {os.path.join(out, C.CATALOG_FILE)} ({size / 2**20:.0f} MiB)")
    print(f"  patchable: {sum(1 for a in agent_rows if a['patchable'])}")
    print("Reminder: these are Valve's assets. Personal use only, do not redistribute.")


def special_shaders_only(args, out, game):
    """Add the special shader textures to an existing library (catalog.json
    updated in place, nothing else exported)."""
    cat_path = os.path.join(out, C.CATALOG_FILE)
    if not os.path.isfile(cat_path):
        raise SystemExit(f"no library in {out} ({C.CATALOG_FILE} missing)")
    cs2 = find_cs2(args.cs2)
    exe = find_s2v(args.s2v, os.path.join(out, "_tools"), args.download_s2v)
    export_special_shaders(exe, os.path.join(cs2, "pak01_dir.vpk"), game)
    with open(cat_path, encoding="utf-8") as fh:
        catalog = json.load(fh)
    warnings = []
    catalog["special_shaders"] = special_shader_entries(out, game, warnings)
    with open(cat_path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(catalog, fh, indent=1, ensure_ascii=False)
    for w in warnings:
        print("  warning: " + w)
    print(f"special shaders: {', '.join(sorted(catalog['special_shaders'])) or 'none'} -> {cat_path}")


if __name__ == "__main__":
    main()
