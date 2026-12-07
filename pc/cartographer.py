#!/usr/bin/env python3
import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from filetypes import file_category as room_category  # noqa: E402
from privacy import Privacy  # noqa: E402

HOME = Path(os.environ.get("AGENT_WORLD_ROOT") or Path.home())
MAX_DEPTH = 7
MAX_CHILDREN_PER_STREET = 40
MAX_FILES_PER_ROOM = 30
MAX_FILE_NAME_LENGTH = 40
PROTECTED_FILE_LABEL = "file protetto"
OUTPUT_PATH = Path(os.environ.get("AGENT_WORLD_MAP_OUT") or Path(__file__).resolve().parent / "map.json")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "hooks"))
from world_common import load_profile  # noqa: E402

PI_HOST = os.environ.get("AGENT_WORLD_SSH") or load_profile(os.environ.get("AGENT_WORLD_PROFILE", "claude")).get("ssh")
PI_DESTINATION = f"{PI_HOST}:agent_world/map.json" if PI_HOST else None
FLOOR_THRESHOLDS = [1_000_000, 50_000_000, 500_000_000, 5_000_000_000]
CATEGORY_EXTENSIONS = {
    "gallery": {"png", "jpg", "jpeg", "gif", "webp", "bmp", "tif", "tiff", "heic", "psd", "xcf", "kra"},
    "cinema": {"mp4", "mov", "mkv", "webm", "avi", "m4v"},
    "music": {"mp3", "wav", "flac", "ogg", "m4a", "aac", "aiff", "mid", "midi"},
    "library": {"pdf", "doc", "docx", "odt", "rtf", "txt", "md", "epub", "pptx", "ppt", "odp", "xlsx", "xls", "ods", "csv"},
    "market": {"zip", "tar", "gz", "tgz", "xz", "bz2", "7z", "rar", "deb", "rpm", "appimage", "iso", "dmg"},
    "studio": {"blend", "blend1", "fbx", "obj", "glb", "gltf", "stl", "uasset", "umap", "usd", "usdz", "3ds"},
}
EXTENSION_CATEGORY = {extension: category for category, extensions in CATEGORY_EXTENSIONS.items() for extension in extensions}
MARKET_FOLDER_NAMES = {"Scaricati", "Downloads"}
MIN_FILES_FOR_TYPE = 3
DOMINANT_SHARE = 0.6


def floors_for(size_bytes):
    return sum(1 for threshold in FLOOR_THRESHOLDS if size_bytes >= threshold)


def file_category(name):
    return EXTENSION_CATEGORY.get(name.rsplit(".", 1)[-1].lower()) if "." in name else None


def building_type(name, category_counts, file_total):
    if name in MARKET_FOLDER_NAMES:
        return "market"
    if file_total < MIN_FILES_FOR_TYPE or not category_counts:
        return None
    category, count = max(category_counts.items(), key=lambda item: item[1])
    return category if count / file_total >= DOMINANT_SHARE else None


def total_size(path):
    size = 0
    for root, dirs, files in os.walk(path, followlinks=False):
        for name in files:
            try:
                size += os.lstat(os.path.join(root, name)).st_size
            except OSError:
                continue
    return size


def scan(path, privacy, depth):
    children, size, file_count, newest = [], 0, 0, 0.0
    category_counts = {}
    room_files = []
    try:
        entries = list(os.scandir(path))
    except OSError:
        return {"children": [], "size": 0, "files": 0, "newest": 0.0, "categories": {}, "room": {}}
    for entry in entries:
        try:
            if entry.is_symlink():
                continue
            if entry.is_file():
                stat = entry.stat()
                size += stat.st_size
                file_count += 1
                newest = max(newest, stat.st_mtime)
                if not entry.name.startswith("."):
                    room_files.append((stat.st_mtime, entry.name))
                category = file_category(entry.name)
                if category:
                    category_counts[category] = category_counts.get(category, 0) + 1
                continue
            if not entry.is_dir():
                continue
        except OSError:
            continue
        kind = privacy.classify_folder(entry.name)
        if kind == "skip":
            continue
        if kind in ("hidden", "vault", "warehouse") or depth >= MAX_DEPTH:
            child_size = total_size(entry.path)
            child = {"n": privacy.display_name(entry.name), "k": kind if depth < MAX_DEPTH or kind != "folder" else "folder",
                     "s": child_size, "c": []}
        else:
            inner = scan(entry.path, privacy, depth + 1)
            child_size = inner["size"]
            newest = max(newest, inner["newest"])
            file_count += inner["files"]
            for category, count in inner["categories"].items():
                category_counts[category] = category_counts.get(category, 0) + count
            is_project = os.path.isdir(os.path.join(entry.path, ".git"))
            child = {"n": privacy.display_name(entry.name), "k": "project" if is_project else "folder", "s": child_size,
                     "c": inner["children"], "m": round(inner["newest"]), **inner["room"]}
            if is_project:
                child["d"] = git_dirty_count(entry.path)
            else:
                kind_hint = building_type(entry.name, inner["categories"], inner["files"])
                if kind_hint:
                    child["t"] = kind_hint
        size += child_size
        children.append(child)
    children.sort(key=lambda child: child["s"], reverse=True)
    children = sorted(children[:MAX_CHILDREN_PER_STREET], key=lambda child: child["n"].lower())
    seen_names = {}
    for child in children:
        seen_names[child["n"]] = seen_names.get(child["n"], 0) + 1
        if seen_names[child["n"]] > 1:
            child["n"] = f"{child['n']} {seen_names[child['n']]}"
    for child in children:
        child["f"] = floors_for(child.pop("s"))
    return {"children": children, "size": size, "files": file_count, "newest": newest, "categories": category_counts,
            "room": room_contents(room_files, privacy)}


def room_contents(room_files, privacy):
    """I file più recenti di una cartella, come oggetti della sua stanza: nome pubblico e categoria, mai il contenuto."""
    room_files.sort(reverse=True)
    shown, seen = [], set()
    for _, name in room_files:
        if privacy.is_secret_name(name):
            label, category = PROTECTED_FILE_LABEL, "vault"
        else:
            label, category = privacy.display_name(name)[:MAX_FILE_NAME_LENGTH], room_category(name)
        if label in seen:
            continue
        seen.add(label)
        shown.append([label, category])
    content = {}
    if shown:
        content["x"] = sorted(shown[:MAX_FILES_PER_ROOM], key=lambda item: item[0].lower())
    if len(shown) > MAX_FILES_PER_ROOM:
        content["xn"] = len(shown) - MAX_FILES_PER_ROOM
    return content


def git_dirty_count(path):
    try:
        result = subprocess.run(["git", "-C", path, "status", "--porcelain"], capture_output=True, text=True, timeout=10)
        return len([line for line in result.stdout.splitlines() if line.strip()])
    except (OSError, subprocess.TimeoutExpired):
        return 0


def build_map():
    started = time.time()
    root = scan(str(HOME), Privacy(), depth=1)
    return {"generated": round(time.time()), "seconds": round(time.time() - started, 1), "streets": root["children"]}


def main():
    parser = argparse.ArgumentParser(description="Mappa la home in una città per agent world (solo metadati).")
    parser.add_argument("--send", action="store_true", help="copia la mappa sulla Raspberry")
    args = parser.parse_args()
    world_map = build_map()
    temporary = OUTPUT_PATH.with_suffix(".tmp")
    temporary.write_text(json.dumps(world_map, ensure_ascii=False, separators=(",", ":")))
    temporary.replace(OUTPUT_PATH)
    print(f"mappa: {OUTPUT_PATH} ({OUTPUT_PATH.stat().st_size // 1024} KB, {world_map['seconds']} s)")
    if args.send:
        if PI_DESTINATION is None:
            raise SystemExit("manca la chiave \"ssh\" nel profilo: non so a quale Pi mandare la mappa")
        subprocess.run(["scp", "-q", "-o", "BatchMode=yes", str(OUTPUT_PATH), PI_DESTINATION], check=True, timeout=30)
        print("inviata alla Raspberry")


if __name__ == "__main__":
    main()
