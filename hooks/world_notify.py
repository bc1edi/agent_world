#!/usr/bin/env python3
"""Adattatore di Claude Code: traduce gli eventi degli hook in eventi neutri per agent world."""
import json
import os
import shlex
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from world_common import Privacy, describe_file_target, helpers_enabled, load_profile, publish  # noqa: E402

PROFILE_NAME = os.environ.get("AGENT_WORLD_PROFILE", "claude")
KNOWN_HELPER_KINDS = {"general-purpose", "Explore", "Plan"}
WEB_TOOLS = {"WebFetch", "WebSearch"}
FILE_TOOLS = {"Read", "Grep", "Glob", "Edit", "MultiEdit", "Write", "NotebookEdit"}
IGNORED_HELPER_TOOLS = {"SubagentHandback"}
EDIT_TOOLS = {"Edit", "MultiEdit", "Write", "NotebookEdit"}
COMMAND_SEPARATORS = re.compile(r"&&|\|\||;|\||\n")
GIT_OPTIONS_WITH_VALUE = {"-C", "-c", "--git-dir", "--work-tree"}
TEST_RUNNERS = {"pytest", "py.test", "jest", "vitest", "phpunit", "unittest"}
TEST_COMMAND_OWNERS = {"npm", "pnpm", "yarn", "bun", "cargo", "go", "make", "dotnet", "mvn", "gradle"}
TEST_WORDS = {"test", "tests", "check"}

TEXTS = {
    "it": {
        "Read": "legge", "Edit": "modifica", "MultiEdit": "modifica", "Write": "scrive", "NotebookEdit": "modifica",
        "Grep": "cerca nel codice", "Glob": "cerca file", "WebFetch": "legge una pagina web", "WebSearch": "cerca sul web",
        "Agent": "chiede aiuto a un assistente", "Task": "chiede aiuto a un assistente", "REPL": "esegue uno script",
        "runs": "esegue", "a_command": "un comando", "external": "usa uno strumento esterno", "works": "lavora",
        "started": "sessione avviata", "thinking": "sta pensando…", "failed_step": "un passaggio non è riuscito",
        "next_message": "aspetta il tuo prossimo messaggio", "needs_you": "ha bisogno di te",
        "compacting": "riordina la memoria", "done": "fatto, tocca a te", "stopped": "si è fermato per un errore",
    },
    "en": {
        "Read": "reads", "Edit": "edits", "MultiEdit": "edits", "Write": "writes", "NotebookEdit": "edits",
        "Grep": "searches the code", "Glob": "looks for files", "WebFetch": "reads a web page", "WebSearch": "searches the web",
        "Agent": "briefs a sub agent", "Task": "briefs a sub agent", "REPL": "runs a script",
        "runs": "runs", "a_command": "a command", "external": "uses an external tool", "works": "working",
        "started": "session started", "thinking": "thinking…", "failed_step": "a step failed",
        "next_message": "waiting for your next message", "needs_you": "needs you",
        "compacting": "tidying up memory", "done": "done, your turn", "stopped": "stopped by an error",
    },
}


def text(key, fallback=None):
    table = TEXTS[load_profile(PROFILE_NAME).get("language", "it")]
    return table.get(key, table[fallback] if fallback else key)


def program_name(command):
    for word in command.split():
        if "=" not in word:
            return os.path.basename(word)[:20]
    return text("a_command")


def describe_tool(tool_name, tool_input, privacy):
    target = tool_input.get("file_path") or tool_input.get("notebook_path") or ""
    if tool_name == "Bash":
        return f"{text('runs')} {program_name(tool_input.get('command', ''))}", ""
    if tool_name.startswith("mcp__"):
        return text("external"), ""
    verb = text(tool_name, "works")
    if not target:
        return verb, ""
    return f"{verb} {describe_file_target(target, privacy)}", target


def describe(event, privacy):
    hook = event.get("hook_event_name", "")
    tool_name = event.get("tool_name", "")
    if hook == "SessionStart":
        return "idle", text("started"), ""
    if hook == "UserPromptSubmit":
        return "working", text("thinking"), ""
    if hook == "PreToolUse":
        activity, target = describe_tool(tool_name, event.get("tool_input") or {}, privacy)
        return "working", activity, target
    if hook == "PostToolUseFailure":
        return "error", text("failed_step"), ""
    if hook in ("PermissionRequest", "Notification"):
        if event.get("notification_type") == "idle_prompt":
            return "done", text("next_message"), ""
        return "waiting", text("needs_you"), ""
    if hook == "PreCompact":
        return "working", text("compacting"), ""
    if hook == "Stop":
        return "done", text("done"), ""
    if hook == "StopFailure":
        return "error", text("stopped"), ""
    if hook == "SessionEnd":
        return "end", "", ""
    return None


def git_subcommand(tokens):
    index = 1
    while index < len(tokens) and tokens[index].startswith("-"):
        index += 2 if tokens[index] in GIT_OPTIONS_WITH_VALUE else 1
    return tokens[index] if index < len(tokens) else ""


def runs_tests(tokens):
    program = os.path.basename(tokens[0])
    if program in TEST_RUNNERS:
        return True
    if program.startswith("python") and "-m" in tokens[:-1]:
        return tokens[tokens.index("-m") + 1] in TEST_RUNNERS
    if program == "npx":
        return len(tokens) > 1 and os.path.basename(tokens[1]) in TEST_RUNNERS
    return program in TEST_COMMAND_OWNERS and bool(set(tokens[1:]) & TEST_WORDS)


def command_signals(command):
    """Che cosa ha fatto un comando di shell: commit, push, test. Mai il testo del comando."""
    signals = []
    for segment in COMMAND_SEPARATORS.split(command or ""):
        tokens = segment.split()
        while tokens and "=" in tokens[0] and not tokens[0].startswith("-"):
            tokens = tokens[1:]
        if not tokens:
            continue
        if os.path.basename(tokens[0]) == "git":
            subcommand = git_subcommand(tokens)
            if subcommand in ("commit", "push"):
                signals.append(subcommand)
        elif runs_tests(tokens):
            signals.append("tests")
    return list(dict.fromkeys(signals))


def command_words(segment):
    try:
        return shlex.split(segment, comments=True)
    except ValueError:
        return segment.split()


def moved_into(base, folder):
    """La cartella dopo un `cd`. La shell può esserci già: l'hook riceve la cartella di fine comando."""
    target = os.path.normpath(os.path.join(base, os.path.expanduser(folder)))
    return target if os.path.isdir(target) else base


def path_changes(command, cwd):
    """Che cosa è nato o sparito dopo un comando di shell. Si controlla il disco, non si crede al comando."""
    created, removed, base = [], [], cwd or os.getcwd()
    for segment in COMMAND_SEPARATORS.split(command or ""):
        words = command_words(segment)
        if len(words) < 2:
            continue
        program, arguments = os.path.basename(words[0]), []
        for word in words[1:]:
            if word.startswith((">", "2>", "<")):
                break
            if not word.startswith("-") and not any(sign in word for sign in "*?$`"):
                arguments.append(os.path.normpath(os.path.join(base, os.path.expanduser(word))))
        if program == "cd":
            base = moved_into(base, words[1])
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


def file_changes(event):
    hook, tool_name = event.get("hook_event_name", ""), event.get("tool_name", "")
    tool_input = event.get("tool_input") or {}
    if hook == "PreToolUse" and tool_name in ("Write", "NotebookEdit"):
        target = tool_input.get("file_path") or tool_input.get("notebook_path") or ""
        return ([target], []) if target and not os.path.exists(target) else ([], [])
    if hook in ("PostToolUse", "PostToolUseFailure") and tool_name == "Bash":
        return path_changes(tool_input.get("command", ""), event.get("cwd"))
    return [], []


def action_for(event):
    """La posa del protagonista: think, edit oppure work. Vuota se l'evento non cambia il lavoro."""
    hook = event.get("hook_event_name", "")
    if hook in ("UserPromptSubmit", "PreCompact"):
        return "think"
    if hook == "PreToolUse":
        return "edit" if event.get("tool_name") in EDIT_TOOLS else "work"
    return ""


def helper_kind(event):
    """Il tipo dell'aiutante, mai il testo del suo compito. I nomi personalizzati non escono dal PC."""
    agent_type = event.get("agent_type")
    return agent_type if agent_type in KNOWN_HELPER_KINDS else "other"


def tool_class(tool_name):
    if tool_name in WEB_TOOLS:
        return "web"
    if tool_name in FILE_TOOLS:
        return "files"
    return "shell" if tool_name == "Bash" else "other"


def describe_helper(event, privacy):
    """Evento neutro per un aiutante (subagente), oppure None se non va mostrato."""
    hook = event.get("hook_event_name", "")
    helper = {"id": str(event["agent_id"]), "kind": helper_kind(event)}
    if hook == "SubagentStart":
        helper["event"] = "helper_start"
        return {"state": "working", "activity": "", "target": "", "helper": helper}
    if hook == "SubagentStop":
        helper["event"] = "helper_stop"
        return {"state": "done", "activity": "", "target": "", "helper": helper}
    if hook == "PreToolUse" and event.get("tool_name") not in IGNORED_HELPER_TOOLS:
        _, target = describe_tool(event.get("tool_name", ""), event.get("tool_input") or {}, privacy)
        helper["event"] = "helper_activity"
        helper["tool_class"] = tool_class(event.get("tool_name", ""))
        return {"state": "working", "activity": "", "target": target, "helper": helper}
    return None


def main():
    try:
        event = json.load(sys.stdin)
        privacy = Privacy()
        created, removed = file_changes(event)
        if created or removed:
            publish({"session_id": event.get("session_id", "default"), "cwd": event.get("cwd"),
                     "created": created, "removed": removed}, PROFILE_NAME)
        is_helper_event = bool(event.get("agent_id")) or event.get("hook_event_name", "").startswith("Subagent")
        if is_helper_event and helpers_enabled(load_profile(PROFILE_NAME)):
            helper_event = describe_helper(event, privacy)
            if helper_event:
                publish({"session_id": event.get("session_id", "default"), "cwd": event.get("cwd"), **helper_event}, PROFILE_NAME)
            return
        hook = event.get("hook_event_name", "")
        signals = command_signals((event.get("tool_input") or {}).get("command", "")) if event.get("tool_name") == "Bash" else []
        if hook == "PostToolUse":
            success = [{"commit": "commit", "push": "push", "tests": "tests_ok"}[name] for name in signals]
            if success:
                publish({"session_id": event.get("session_id", "default"), "cwd": event.get("cwd"), "signals": success}, PROFILE_NAME)
            return
        description = describe(event, privacy)
        if description is None:
            return
        state, activity, target = description
        message = {"session_id": event.get("session_id", "default"), "cwd": event.get("cwd"),
                   "state": state, "activity": activity, "target": target, "action": action_for(event)}
        if hook == "PostToolUseFailure" and "tests" in signals:
            message["signals"] = ["tests_fail"]
        publish(message, PROFILE_NAME)
    except Exception:
        pass


if __name__ == "__main__":
    main()
