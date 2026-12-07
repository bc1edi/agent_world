"""Parte comune degli hook di agent world: privacy, percorsi, elenco della stanza e invio al Pi.

Ogni agente (Claude Code, Gemini CLI, Codex, OpenCode, OpenClaw, Hermes, agenti locali...)
ha il suo adattatore che traduce i propri eventi in un evento neutro e lo passa a `publish`.
Un evento neutro è un dizionario con:
session_id, cwd, state, activity, target (percorso assoluto del file toccato, oppure ""),
e opzionalmente (Protocol v2): agent, model, interaction.
"""
import json
import os
import re
import shlex
import socket
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pc"))
from filetypes import file_category  # noqa: E402
from privacy import PROTECTED_FILE_LABEL, Privacy  # noqa: E402

PROTOCOL_VERSION = 2

PROFILES_DIR = Path(__file__).resolve().parent.parent / "pi" / "profiles"
HOME = os.environ.get("AGENT_WORLD_ROOT") or str(Path.home())
HOOK_DISABLE_FILE = Path(os.environ.get("AGENT_WORLD_DISABLE_FILE") or (Path.home() / ".config" / "agent-world" / "hooks.disabled"))
MAX_ROOM_OBJECTS = 18
MAX_SCANDIR_ENTRIES = 400
MAX_NAME_LENGTH = 40
MAX_MODEL_LENGTH = 18


def hooks_active():
    """Ritorna False se gli hook sono stati messi in pausa via aw-hook / /hook o AGENT_WORLD_DISABLED=1."""
    if os.environ.get("AGENT_WORLD_DISABLED", "").strip().lower() in ("1", "true", "yes", "off"):
        return False
    disable_file = os.environ.get("AGENT_WORLD_DISABLE_FILE")
    path = Path(disable_file) if disable_file else HOOK_DISABLE_FILE
    return not path.exists()

KNOWN_AGENTS = ("claude", "gemini", "codex", "opencode", "openclaw", "hermes", "local", "custom")
AGENT_ALIASES = {
    "claude-code": "claude",
    "claude_code": "claude",
    "claudecode": "claude",
    "gemini-cli": "gemini",
    "gemini_cli": "gemini",
    "geminicli": "gemini",
    "openai-codex": "codex",
    "openai_codex": "codex",
    "codex-cli": "codex",
    "open-code": "opencode",
    "open_code": "opencode",
    "open-claw": "openclaw",
    "open_claw": "openclaw",
    "hermes-agent": "hermes",
    "hermes_agent": "hermes",
    "ollama": "local",
    "llama": "local",
    "llama.cpp": "local",
    "llamacpp": "local",
    "lmstudio": "local",
    "lm-studio": "local",
    "vllm": "local",
    "aider": "local",
    "goose": "local",
    "cline": "local",
    "roo": "local",
    "roo-code": "local",
}

KNOWN_INTERACTIONS = ("read", "edit", "search", "shell", "web", "think", "wait", "done", "error", "work")

COMMAND_SEPARATORS = re.compile(r"&&|\|\||;|\||\n")
GIT_OPTIONS_WITH_VALUE = {"-C", "-c", "--git-dir", "--work-tree"}
TEST_RUNNERS = {"pytest", "py.test", "jest", "vitest", "phpunit", "unittest", "mocha", "rspec"}
TEST_COMMAND_OWNERS = {"npm", "pnpm", "yarn", "bun", "deno", "cargo", "go", "make", "dotnet", "mvn", "gradle", "just"}
TEST_WORDS = {"test", "tests", "check"}

_IPV4_RE = re.compile(r"^\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?$")
_API_KEY_RE = re.compile(r"^(?:sk|pk|rk|ghp|gho|ghu|xox[bap]|AIza)[-_][A-Za-z0-9_-]{8,}$")
_PROVIDER_PREFIX_RE = re.compile(r"^[A-Za-z0-9_-]+/")
_SAFE_MODEL_CHARS_RE = re.compile(r"[^A-Za-z0-9._:-]")

_TOOL_INTERACTIONS = {
    # read
    "read": "read",
    "read_file": "read",
    "read_many_files": "read",
    "view_file": "read",
    "view_file_outline": "read",
    "view_code_item": "read",
    "open_file": "read",
    "cat": "read",
    "todoread": "read",
    "todo_read": "read",
    "list_dir": "read",
    "list_files": "read",
    "list": "read",
    "ls": "read",
    "dir": "read",
    # edit
    "edit": "edit",
    "multiedit": "edit",
    "multi_edit": "edit",
    "write": "edit",
    "write_file": "edit",
    "create_file": "edit",
    "notebookedit": "edit",
    "notebook_edit": "edit",
    "edit_file": "edit",
    "replace": "edit",
    "replace_file_content": "edit",
    "multi_replace_file_content": "edit",
    "apply_patch": "edit",
    "patch": "edit",
    "delete_file": "edit",
    "remove_file": "edit",
    "todowrite": "edit",
    "todo_write": "edit",
    # search
    "grep": "search",
    "grep_search": "search",
    "grep_files": "search",
    "glob": "search",
    "search": "search",
    "search_files": "search",
    "find": "search",
    "find_files": "search",
    "find_by_name": "search",
    "ripgrep": "search",
    "rg": "search",
    "codebase_search": "search",
    "toolsearch": "search",
    "tool_search": "search",
    # shell
    "bash": "shell",
    "shell": "shell",
    "run_shell_command": "shell",
    "run_command": "shell",
    "exec": "shell",
    "exec_command": "shell",
    "local_shell": "shell",
    "container.exec": "shell",
    "terminal": "shell",
    "execute_code": "shell",
    "repl": "shell",
    "command": "shell",
    "process": "shell",
    # web
    "webfetch": "web",
    "web_fetch": "web",
    "websearch": "web",
    "web_search": "web",
    "google_web_search": "web",
    "search_web": "web",
    "web_extract": "web",
    "web_crawl": "web",
    "open_url": "web",
    "fetch_url": "web",
    "read_url_content": "web",
    "browser": "web",
    # work
    "agent": "work",
    "task": "work",
    "delegate_task": "work",
    "subagent": "work",
    "skill": "work",
}

_GENERIC_TOOL_TEXTS = {
    "it": {
        "read": "legge",
        "edit": "modifica",
        "write": "scrive",
        "search": "cerca nel codice",
        "glob": "cerca file",
        "web_fetch": "legge una pagina web",
        "web_search": "cerca sul web",
        "runs": "esegue",
        "a_command": "un comando",
        "external": "usa uno strumento esterno",
        "agent": "chiede aiuto a un assistente",
        "work": "lavora",
    },
    "en": {
        "read": "reads",
        "edit": "edits",
        "write": "writes",
        "search": "searches the code",
        "glob": "looks for files",
        "web_fetch": "reads a web page",
        "web_search": "searches the web",
        "runs": "runs",
        "a_command": "a command",
        "external": "uses an external tool",
        "agent": "briefs a sub agent",
        "work": "working",
    },
}


def sanitize_agent(name):
    """Normalizza il nome dell'agente in uno dei KNOWN_AGENTS, altrimenti 'custom'."""
    if not isinstance(name, str):
        return "custom"
    key = name.strip().lower()
    if not key:
        return "custom"
    if key in KNOWN_AGENTS:
        return key
    return AGENT_ALIASES.get(key, "custom")


def sanitize_model(name, privacy=None):
    """Pulisce e abbrevia il nome del modello scartando URL, IP, percorsi, email o segreti."""
    if not isinstance(name, str):
        return ""
    s = name.strip()
    if not s or "://" in s or "@" in s or "\\" in s or ".." in s or s.startswith(("/", "~", ".")):
        return ""
    privacy = privacy or Privacy()
    if privacy.looks_like_token(s) or privacy.is_secret_name(s) or _API_KEY_RE.match(s):
        return ""
    if "/" in s:
        if not _PROVIDER_PREFIX_RE.match(s):
            return ""
        s = _PROVIDER_PREFIX_RE.sub("", s, count=1)
        if not s or "/" in s:
            return ""
    if _IPV4_RE.match(s) or privacy.looks_like_token(s) or privacy.is_secret_name(s) or _API_KEY_RE.match(s):
        return ""
    s = _SAFE_MODEL_CHARS_RE.sub("", s)
    if not s:
        return ""
    s = _shorten_model_name(s)
    return s[:MAX_MODEL_LENGTH]


def _shorten_model_name(s):
    """Rimuove suffissi verbosi (date, preview, latest) da nomi Claude/Gemini/OpenAI/locali."""
    s = re.sub(r":latest$", "", s, flags=re.IGNORECASE)
    s = re.sub(r"-(?:\d{8}|\d{4}-\d{2}-\d{2})$", "", s)
    s = re.sub(r"-(?:preview|exp|experimental|latest)(?:-[\d-]+)?$", "", s, flags=re.IGNORECASE)
    s = re.sub(r"-(?:\d{8}|\d{4}-\d{2}-\d{2})$", "", s)
    if s.lower().startswith("claude-"):
        s = s[len("claude-"):]
        s = re.sub(r"^(sonnet|opus|haiku)-(\d+)-(\d+)$", r"\1-\2.\3", s, flags=re.IGNORECASE)
        s = re.sub(r"^(\d+)-(\d+)-(sonnet|opus|haiku)$", r"\1.\2-\3", s, flags=re.IGNORECASE)
    return s


def load_profile(name=None):
    """Il profilo pubblico, più le scelte locali in <nome>.local.json, con fallback sicuro a multi/claude."""
    env_profile = os.environ.get("AGENT_WORLD_PROFILE")
    candidates = []
    for candidate in (env_profile, name, "multi", "claude"):
        if candidate and candidate not in candidates:
            candidates.append(candidate)
    for candidate in candidates:
        path = PROFILES_DIR / f"{candidate}.json"
        if not path.is_file():
            continue
        try:
            profile = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        local = PROFILES_DIR / f"{candidate}.local.json"
        if not local.is_file() and candidate == "multi":
            fallback_local = PROFILES_DIR / "claude.local.json"
            if fallback_local.is_file():
                local = fallback_local
        if local.is_file():
            try:
                profile.update(json.loads(local.read_text()))
            except (OSError, ValueError):
                pass
        return profile
    raise FileNotFoundError(f"No valid profile found among: {candidates}")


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
    entries = []
    try:
        with os.scandir(folder) as it:
            for entry in it:
                if len(entries) >= MAX_SCANDIR_ENTRIES:
                    break
                if not entry.name.startswith(".") and entry.is_file(follow_symlinks=False):
                    entries.append(entry)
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


def _git_subcommand(tokens):
    index = 1
    while index < len(tokens) and tokens[index].startswith("-"):
        index += 2 if tokens[index] in GIT_OPTIONS_WITH_VALUE else 1
    return tokens[index] if index < len(tokens) else ""


def _runs_tests(tokens):
    program = os.path.basename(tokens[0])
    if program in TEST_RUNNERS:
        return True
    if program.startswith("python") and "-m" in tokens[:-1]:
        return tokens[tokens.index("-m") + 1] in TEST_RUNNERS
    if program == "npx":
        return len(tokens) > 1 and os.path.basename(tokens[1]) in TEST_RUNNERS
    if program in ("uv", "poetry") and len(tokens) > 2 and tokens[1] == "run":
        return os.path.basename(tokens[2]) in TEST_RUNNERS
    return program in TEST_COMMAND_OWNERS and bool(set(tokens[1:]) & TEST_WORDS)


def command_signals(command):
    """Che cosa ha fatto un comando di shell: commit, push, tests. Mai il testo del comando."""
    signals = []
    for segment in COMMAND_SEPARATORS.split(command or ""):
        tokens = segment.split()
        while tokens and "=" in tokens[0] and not tokens[0].startswith("-"):
            tokens = tokens[1:]
        if not tokens:
            continue
        if os.path.basename(tokens[0]) == "git":
            subcommand = _git_subcommand(tokens)
            if subcommand in ("commit", "push"):
                signals.append(subcommand)
        elif _runs_tests(tokens):
            signals.append("tests")
    return list(dict.fromkeys(signals))


def _command_words(segment):
    try:
        return shlex.split(segment, comments=True)
    except ValueError:
        return segment.split()


def _moved_into(base, folder):
    """La cartella dopo un `cd`. La shell può esserci già: l'hook riceve la cartella di fine comando."""
    target = os.path.normpath(os.path.join(base, os.path.expanduser(folder)))
    return target if os.path.isdir(target) else base


def path_changes(command, cwd):
    """Che cosa è nato o sparito dopo un comando di shell. Si controlla il disco, non si crede al comando."""
    created, removed, base = [], [], cwd or os.getcwd()
    for segment in COMMAND_SEPARATORS.split(command or ""):
        words = _command_words(segment)
        if len(words) < 2:
            continue
        program, arguments = os.path.basename(words[0]), []
        for word in words[1:]:
            if word.startswith((">", "2>", "<")):
                break
            if not word.startswith("-") and not any(sign in word for sign in "*?$`"):
                arguments.append(os.path.normpath(os.path.join(base, os.path.expanduser(word))))
        if program == "cd":
            base = _moved_into(base, words[1])
        elif program in ("mkdir", "touch"):
            created += arguments
        elif program in ("rm", "rmdir", "unlink", "trash"):
            removed += arguments
        elif program in ("mv", "cp") and len(arguments) > 1:
            destination = arguments[-1]
            for source in arguments[:-1]:
                inside = os.path.join(destination, os.path.basename(source))
                created.append(inside if os.path.isdir(destination) and os.path.exists(inside) else destination)
                if program == "mv":
                    removed.append(source)
    return ([path for path in dict.fromkeys(created) if os.path.exists(path)],
            [path for path in dict.fromkeys(removed) if not os.path.exists(path)])


def classify_tool_interaction(tool_name):
    """Mappa il nome strumento di qualsiasi agente in read/edit/search/shell/web/work."""
    if not isinstance(tool_name, str):
        return "work"
    low = tool_name.strip().lower()
    if not low:
        return "work"
    if low in _TOOL_INTERACTIONS:
        return _TOOL_INTERACTIONS[low]
    # Estrae la parte finale di nomi MCP/prefissati (es. mcp__server__tool_name)
    tail = low.split("__")[-1] if "__" in low else low.split(":")[-1]
    if tail in _TOOL_INTERACTIONS:
        return _TOOL_INTERACTIONS[tail]
    tokens = set(re.split(r"[_.\-]+", tail))
    if tokens & {"web", "fetch", "url", "browser", "crawl", "scrape", "http"}:
        return "web"
    if tokens & {"shell", "bash", "exec", "terminal", "command", "cmd"}:
        return "shell"
    if tokens & {"search", "grep", "glob", "find", "lookup"}:
        return "search"
    if tokens & {"edit", "write", "patch", "replace", "create", "delete", "update", "save"}:
        return "edit"
    if tokens & {"read", "view", "get", "list", "cat", "inspect", "show"}:
        return "read"
    return "work"


def _extract_program_name(command, privacy, fallback):
    for word in (command or "").split():
        if "=" not in word:
            prog = os.path.basename(word)[:20]
            if not prog or privacy.looks_like_token(prog) or privacy.is_secret_name(prog):
                return fallback
            return prog
    return fallback


def _extract_target_path(tool_input):
    for key in ("file_path", "notebook_path", "path", "TargetFile", "AbsolutePath", "target_file", "filename", "file"):
        value = tool_input.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _extract_command(tool_input):
    for key in ("command", "cmd", "script", "code"):
        value = tool_input.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return ""


def describe_generic_tool(tool_name, tool_input, privacy, language="en"):
    """Descrizione sicura e neutra per uno strumento di qualsiasi agente: (activity, target_path, interaction)."""
    privacy = privacy or Privacy()
    tool_input = tool_input if isinstance(tool_input, dict) else {}
    texts = _GENERIC_TOOL_TEXTS.get(language, _GENERIC_TOOL_TEXTS["en"])
    interaction = classify_tool_interaction(tool_name)
    low = (tool_name or "").strip().lower()

    if interaction == "shell":
        prog = _extract_program_name(_extract_command(tool_input), privacy, texts["a_command"])
        return f"{texts['runs']} {prog}", "", "shell"

    if low.startswith("mcp__") or low.startswith("mcp:"):
        return texts["external"], "", interaction

    if interaction == "web":
        if any(word in low for word in ("search", "google")):
            return texts["web_search"], "", "web"
        return texts["web_fetch"], "", "web"

    target = _extract_target_path(tool_input)
    if interaction == "edit":
        verb = texts["write"] if any(word in low for word in ("write", "create")) else texts["edit"]
    elif interaction == "search":
        verb = texts["glob"] if any(word in low for word in ("glob", "find")) else texts["search"]
    elif interaction == "read":
        verb = texts["read"]
    elif any(word in low for word in ("agent", "task", "subagent")):
        verb = texts["agent"]
    else:
        verb = texts["work"]

    if not target or interaction not in ("read", "edit", "search"):
        return verb, "", interaction
    return f"{verb} {describe_file_target(target, privacy)}", target, interaction


def _session_identity(event, privacy):
    raw_sid = str(event.get("session_id", "default"))
    raw_agent = event.get("agent")
    agent = sanitize_agent(raw_agent) if raw_agent else None
    if agent:
        prefix = f"{agent}:"
        sid = (raw_sid if raw_sid.startswith(prefix) else f"{prefix}{raw_sid}")[:24]
    else:
        sid = raw_sid[:12]
    model = sanitize_model(event["model"], privacy) if event.get("model") else ""
    return sid, agent, model


def _apply_v2_identity(message, agent, model):
    if agent:
        message["agent"] = agent
    if model:
        message["model"] = model
    return message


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
    sid, agent, model = _session_identity(event, privacy)
    message = {"v": PROTOCOL_VERSION, "sid": sid, "event": "change",
               "created": created[:8], "removed": removed[:8]}
    return _apply_v2_identity(message, agent, model)


def build_message(event, privacy):
    """Trasforma un evento neutro nel messaggio UDP (Protocol v2, compatibile v1) per il Pi."""
    target = event.get("target", "")
    project, path = public_location(event.get("cwd") or os.getcwd(), target, privacy)
    sid, agent, model = _session_identity(event, privacy)

    if "state" not in event and event.get("signals"):
        message = {"v": PROTOCOL_VERSION, "sid": sid, "event": "signal",
                   "signals": list(event["signals"]), "project": project, "path": path}
        return _apply_v2_identity(message, agent, model)

    helper = event.get("helper")
    if helper:
        message = {"v": PROTOCOL_VERSION, "sid": sid, "event": helper["event"],
                   "helper": str(helper["id"])[:12], "kind": helper["kind"],
                   "tool_class": helper.get("tool_class", ""), "project": project, "path": path}
        return _apply_v2_identity(message, agent, model)

    message = {
        "v": PROTOCOL_VERSION,
        "sid": sid,
        "project": project,
        "path": path,
        "activity": event["activity"],
        "state": event["state"],
    }
    _apply_v2_identity(message, agent, model)

    interaction = event.get("interaction")
    if interaction in KNOWN_INTERACTIONS:
        message["interaction"] = interaction
        if not event.get("action"):
            message["action"] = "edit" if interaction == "edit" else ("think" if interaction == "think" else "work")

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
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
        sender.settimeout(0.25)
        sender.sendto(json.dumps(message, ensure_ascii=False).encode("utf-8"), address)


def publish(event, profile_name=None):
    """Punto d'ingresso per gli adattatori: non solleva mai errori, per non disturbare l'agente."""
    try:
        if not hooks_active():
            return
        profile = load_profile(profile_name)
        privacy = Privacy()
        if "created" in event:
            message = change_message(event, privacy) if changes_enabled(profile) else None
            if message:
                send(message, world_address(profile))
            return
        if event.get("helper") and not helpers_enabled(profile):
            return
        if "state" not in event and not signals_enabled(profile):
            return
        send(build_message(event, privacy), world_address(profile))
    except Exception:
        pass
