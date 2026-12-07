"""Parte comune degli hook di agent world: privacy, percorsi, elenco della stanza e invio al Pi.

Ogni agente (Claude Code, agy, bitcode...) ha il suo adattatore che traduce i propri eventi in un
evento neutro e lo passa a `publish`. Un evento neutro è un dizionario con:
session_id, cwd, state, activity, target (percorso assoluto del file toccato, oppure "").
"""
import json
import os
import socket
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pc"))
from filetypes import file_category  # noqa: E402
from privacy import PROTECTED_FILE_LABEL, Privacy  # noqa: E402

PROFILES_DIR = Path(__file__).resolve().parent.parent / "pi" / "profiles"
HOME = os.environ.get("AGENT_WORLD_ROOT") or str(Path.home())
MAX_ROOM_OBJECTS = 18
MAX_NAME_LENGTH = 40


def load_profile(name):
    """Il profilo pubblico, più le scelte di casa (indirizzi, lingua) in <nome>.local.json, che resta fuori dal repo."""
    profile = json.loads((PROFILES_DIR / f"{name}.json").read_text())
    local = PROFILES_DIR / f"{name}.local.json"
    if local.exists():
        profile.update(json.loads(local.read_text()))
    return profile


def world_address(profile):
    return os.environ.get("AGENT_WORLD_HOST", profile["host"]), int(os.environ.get("AGENT_WORLD_PORT", profile["port"]))


def home_parts(path):
    if path == HOME:
        return []
    if path.startswith(HOME + "/"):
        return [part for part in path[len(HOME) + 1:].split("/") if part]
    return None


def describe_file_target(target, privacy):
    """Nome del file da mostrare, senza mai rivelare file protetti o di sistema."""
    parts = home_parts(target)
    visible = privacy.public_segments(parts, last_is_file=True) if parts else []
    shown_name = visible[-1] if visible and len(visible) == len(parts) else PROTECTED_FILE_LABEL
    if parts is None:
        shown_name = "un file di sistema"
    return shown_name


def room_listing(target, shown_target_name, privacy):
    folder = os.path.dirname(target)
    try:
        entries = [entry for entry in os.scandir(folder) if entry.is_file(follow_symlinks=False) and not entry.name.startswith(".")]
    except OSError:
        return []
    entries.sort(key=lambda entry: entry.stat().st_mtime, reverse=True)
    listing, seen = [], set()
    for entry in entries:
        if privacy.is_secret_name(entry.name):
            shown = PROTECTED_FILE_LABEL
            category = "vault"
        else:
            shown = privacy.display_name(entry.name)[:MAX_NAME_LENGTH]
            category = file_category(entry.name)
        if shown in seen:
            continue
        seen.add(shown)
        listing.append([shown, category])
    target_entry = next((item for item in listing if item[0] == shown_target_name), None)
    listing = listing[:MAX_ROOM_OBJECTS]
    if target_entry and target_entry not in listing:
        listing[-1] = target_entry
    return sorted(listing, key=lambda item: item[0].lower())


def public_location(cwd, target, privacy):
    cwd_parts = home_parts(cwd) or []
    project_parts = privacy.public_segments(cwd_parts)
    project = project_parts[-1] if project_parts else "home"
    target_parts = home_parts(target) if target else None
    if target_parts:
        return project, privacy.public_segments(target_parts, last_is_file=True)
    return project, project_parts


def helpers_enabled(profile):
    """Gli aiutanti si inviano solo se il Pi li capisce: il profilo lo dichiara con "helpers": true."""
    override = os.environ.get("AGENT_WORLD_HELPERS")
    return override == "1" if override in ("0", "1") else bool(profile.get("helpers"))


def signals_enabled(profile):
    """I segnali (commit, push, test) si inviano solo se il Pi li capisce: "signals": true nel profilo."""
    override = os.environ.get("AGENT_WORLD_SIGNALS")
    return override == "1" if override in ("0", "1") else bool(profile.get("signals"))


def changes_enabled(profile):
    """Creazioni e cancellazioni si inviano solo se il Pi le capisce: "changes": true nel profilo."""
    override = os.environ.get("AGENT_WORLD_CHANGES")
    return override == "1" if override in ("0", "1") else bool(profile.get("changes"))


def public_path(path, privacy, is_file):
    """Le parti del percorso, solo se non c'è nulla da nascondere."""
    parts = home_parts(path)
    if parts and privacy.public_segments(parts, last_is_file=is_file) == parts:
        return parts
    return None


def change_message(event, privacy):
    created, removed = [], []
    for path in event.get("created", []):
        folder = os.path.isdir(path)
        parts = public_path(path, privacy, not folder)
        if parts:
            kind = "folder" if folder else "file"
            created.append([parts, kind, "folder" if folder else file_category(parts[-1])])
    for path in event.get("removed", []):
        parts = public_path(path, privacy, True)
        if parts:
            removed.append(parts)
    if not created and not removed:
        return None
    return {"sid": str(event.get("session_id", "default"))[:12], "event": "change",
            "created": created[:8], "removed": removed[:8]}


def build_message(event, privacy):
    """Trasforma un evento neutro nel messaggio UDP per il Pi."""
    target = event.get("target", "")
    project, path = public_location(event.get("cwd") or os.getcwd(), target, privacy)
    sid = str(event.get("session_id", "default"))[:12]
    if "state" not in event and event.get("signals"):
        return {"sid": sid, "event": "signal", "signals": list(event["signals"]), "project": project, "path": path}
    helper = event.get("helper")
    if helper:
        return {"sid": sid, "event": helper["event"], "helper": helper["id"][:12], "kind": helper["kind"],
                "tool_class": helper.get("tool_class", ""), "project": project, "path": path}
    message = {
        "sid": sid,
        "project": project,
        "path": path,
        "activity": event["activity"],
        "state": event["state"],
    }
    if event.get("action"):
        message["action"] = event["action"]
    if event.get("signals"):
        message["signals"] = list(event["signals"])
    target_parts = home_parts(target) if target else None
    if target_parts and len(path) == len(target_parts) and not os.path.isdir(target):
        message["file"] = True
        room = room_listing(target, path[-1], privacy)
        if room:
            message["room"] = room
    return message


def send(message, address):
    sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sender.sendto(json.dumps(message, ensure_ascii=False).encode("utf-8"), address)


def publish(event, profile_name):
    """Punto d'ingresso per gli adattatori: non solleva mai errori, per non disturbare l'agente."""
    try:
        profile = load_profile(profile_name)
        if "created" in event:
            message = change_message(event, Privacy()) if changes_enabled(profile) else None
            if message:
                send(message, world_address(profile))
            return
        if event.get("helper") and not helpers_enabled(profile):
            return
        if "state" not in event and not signals_enabled(profile):
            return
        send(build_message(event, Privacy()), world_address(profile))
    except Exception:
        pass
