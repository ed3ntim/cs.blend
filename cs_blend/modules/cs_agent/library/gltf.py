# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright (c) 2026 ed3n
"""Read the JSON part of .glb / .gltf files (no geometry), pure Python.

Source2Viewer writes the original CS2 material into each glTF material's
``extras.vmat`` (shader name, Int/Float/Vector/TextureParams). For agents
that holds the patch slots of the body material (see library/patches.py).
Meshes are named ``<model>.vmdl_c.<mesh>``; ``mesh_role`` sorts them into
the parts cs.agent keeps (body, gloves) and the ones it drops
(first-person arms) or hides (defuse kit).
"""

import json
import os
import struct

GLB_MAGIC = 0x46546C67  # b"glTF"
CHUNK_JSON = 0x4E4F534A

ROLE_BODY = "BODY"
ROLE_GLOVES = "GLOVES"
ROLE_FIRSTPERSON = "FIRSTPERSON"
ROLE_DEFUSEKIT = "DEFUSEKIT"


def read_json(path):
    """glTF JSON of a .glb or .gltf file. Raises ValueError for bad files."""
    with open(path, "rb") as fh:
        head = fh.read(12)
        if len(head) == 12 and struct.unpack("<I", head[:4])[0] == GLB_MAGIC:
            length, kind = struct.unpack("<II", fh.read(8))
            if kind != CHUNK_JSON:
                raise ValueError(f"{path}: first GLB chunk is not JSON")
            return json.loads(fh.read(length).decode("utf-8"))
        fh.seek(0)
        try:
            return json.loads(fh.read().decode("utf-8-sig"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"{path}: not a glTF file ({exc})") from None


def material_extras(data):
    """[(material name, vmat dict or None)] in glTF material order."""
    out = []
    for i, mat in enumerate(data.get("materials", [])):
        extras = mat.get("extras") or {}
        vmat = extras.get("vmat") if isinstance(extras, dict) else None
        out.append((mat.get("name") or f"material_{i}", vmat if isinstance(vmat, dict) else None))
    return out


# Textures the glTF export leaves out but cs.agent rebuilds (eyes: the CS2
# shader projects the iris onto the eyeball, see nodes/eye_nodes.py).
EYE_TEXTURES = ("g_tEyeAlbedo1", "g_tEyeMask1")


def extra_textures(data):
    """Compiled textures (.vtex VPK paths) of EYE_TEXTURES in all materials."""
    out = []
    for _name, vmat in material_extras(data):
        params = (vmat or {}).get("TextureParams") or {}
        for key in EYE_TEXTURES:
            vtex = params.get(key)
            if vtex and vtex not in out:
                out.append(vtex)
    return out


def joint_names(data):
    """Bone names of the first skin ([] for unrigged models)."""
    skins = data.get("skins") or []
    nodes = data.get("nodes") or []
    if not skins:
        return []
    return [nodes[i].get("name", f"joint_{i}") for i in skins[0].get("joints", []) if i < len(nodes)]


def has_skin(data):
    return bool(data.get("skins"))


def image_uris(data):
    """Relative image files the glTF references (textures next to the model)."""
    return [img["uri"] for img in data.get("images", []) if img.get("uri") and "://" not in img["uri"]]


def mesh_part(name):
    """'agents\\models\\ctm_sas\\ctm_sas_variantf.vmdl_c.thirdperson_body'
    -> 'thirdperson_body'. Blender's '.001' suffixes are removed."""
    name = name.replace("\\", "/")
    head, _, tail = name.rpartition(".")
    if head and tail.isdigit() and len(tail) == 3:
        name = head
    if ".vmdl_c." in name:
        return name.rsplit(".vmdl_c.", 1)[1]
    if ".vmdl." in name:
        return name.rsplit(".vmdl.", 1)[1]
    return os.path.basename(name)


def mesh_role(name):
    """Role of an agent mesh by its name (see ROLE_*)."""
    part = mesh_part(name).lower()
    if "firstperson" in part:
        return ROLE_FIRSTPERSON
    if "defuse" in part:
        return ROLE_DEFUSEKIT
    if "glove" in part:
        return ROLE_GLOVES
    return ROLE_BODY


def mesh_nodes(data):
    """[(full node name, role, material names)] for every node with a mesh.
    Blender 4.5 cuts object names at 63 bytes ('...vmdl_c.thirdperso'), so
    the add-on matches its imported objects against this list."""
    mats = [m.get("name") or f"material_{i}" for i, m in enumerate(data.get("materials", []))]
    meshes = data.get("meshes", [])
    out = []
    for node in data.get("nodes", []):
        index = node.get("mesh")
        if index is None or index >= len(meshes):
            continue
        name = node.get("name") or meshes[index].get("name") or f"mesh_{index}"
        names = frozenset(mats[p["material"]] for p in meshes[index].get("primitives", [])
                          if isinstance(p.get("material"), int) and p["material"] < len(mats))
        out.append((name, mesh_role(name), names))
    return out


def resolve_node(object_name, material_names, nodes):
    """glTF node (an entry of ``mesh_nodes``) an imported object came from:
    the node whose name starts with the (possibly cut) object name and, if
    that is ambiguous, has the same materials. None if unclear."""
    base = object_name
    head, _, tail = base.rpartition(".")
    if head and tail.isdigit() and len(tail) == 3:
        base = head
    cands = [n for n in nodes if n[0].startswith(base)]
    if len(cands) == 1:
        return cands[0]
    exact = [n for n in cands if n[2] == frozenset(material_names)]
    if len(exact) == 1:
        return exact[0]
    if cands and len({n[1] for n in cands}) == 1:
        return cands[0]  # several nodes, same role: good enough
    return None


def texture_file(vtex_name, search_dirs):
    """PNG Source2Viewer wrote for a compiled texture, looked up by file
    name in ``search_dirs`` ("patches/default/patch_backing_ukmtp_psd_390e66ef.vtex"
    -> "<dir>/patch_backing_ukmtp_psd_390e66ef.png"). '' if not found."""
    if not vtex_name:
        return ""
    base = os.path.basename(vtex_name.replace("\\", "/"))
    stem = base[:-5] if base.lower().endswith(".vtex") else os.path.splitext(base)[0]
    for folder in search_dirs:
        path = os.path.join(folder, stem + ".png")
        if folder and os.path.isfile(path):
            return path
    return ""
