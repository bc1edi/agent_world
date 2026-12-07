# OpenCode Adapter for agent_world

Lightweight OpenCode plugin that publishes OpenCode session and tool activity to `agent_world` using Protocol v2 (`"agent": "opencode"`).

All privacy filtering (`pc/privacy.py`), path normalization, model sanitization, and UDP sending (`hooks/world_common.py`) run inside `adapters/opencode/bridge.py`. The TypeScript plugin only forwards non-content metadata (`sessionID`, `tool`, file path / command program metadata, `model`) in a fire-and-forget subprocess and never throws into OpenCode.

## Hooked Events

- `tool.execute.before` / `tool.execute.after` (`read`, `write`, `edit`, `bash`, `glob`, `grep`, `webfetch`, `websearch`, `task`, plus generic/MCP tools)
- `session.created`, `session.idle`, `session.error`, `session.deleted`
- `permission.asked` / `permission.updated` / `permission.replied`
- Shell signals (`git commit`, `git push`, test pass/fail) and newly created/removed file notifications

## Installation

### Option A: Symlink (recommended)

Symlinking lets `agent-world.ts` automatically locate `bridge.py` in this repository:

```bash
mkdir -p ~/.config/opencode/plugins
ln -s /path/to/raspy/adapters/opencode/agent-world.ts ~/.config/opencode/plugins/agent-world.ts
```

Or install per-project in `.opencode/plugins/agent-world.ts`:

```bash
mkdir -p .opencode/plugins
ln -s /path/to/raspy/adapters/opencode/agent-world.ts .opencode/plugins/agent-world.ts
```

### Option B: Copy with environment variable

If you copy `agent-world.ts` instead of symlinking it, set `AGENT_WORLD_REPO` (or `AGENT_WORLD_OPENCODE_BRIDGE`) in your shell environment so the plugin knows where `bridge.py` lives:

```bash
export AGENT_WORLD_REPO=/path/to/raspy
# Optional overrides:
# export AGENT_WORLD_PROFILE=multi
# export AGENT_WORLD_HOST=192.168.1.50
# export AGENT_WORLD_PORT=9999
```

## Smoke Test

```bash
echo '{"hook":"tool.execute.before","sessionID":"oc-1","cwd":"/home/user/project","model":"anthropic/claude-sonnet-4","tool":"edit","args":{"filePath":"/home/user/project/app.ts"}}' \
  | python3 adapters/opencode/bridge.py
```
