---
name: agent-world
description: "Publish OpenClaw session, command, and compaction metadata to agent_world via UDP (privacy-filtered, no message content)."
metadata:
  {
    "openclaw":
      {
        "emoji": "🌍",
        "events":
          [
            "message:received",
            "message:sent",
            "command:new",
            "command:reset",
            "command:stop",
            "session:compact:before",
            "session:compact:after",
            "agent:bootstrap"
          ],
        "requires": { "bins": ["python3"] }
      }
  }
---

# agent_world Hook for OpenClaw

Publishes OpenClaw lifecycle metadata (`message:received`, `message:sent`, `command:new`, `command:reset`, `command:stop`, `session:compact:before`, `session:compact:after`, `agent:bootstrap`) to `agent_world` (`"agent": "openclaw"`).

Message content, prompts, and conversation text are never read or forwarded. All privacy filtering and UDP publishing run through `adapters/openclaw/bridge.py`, `hooks/world_common.py`, and `pc/privacy.py`.

## Setup

Symlink this folder into `~/.openclaw/hooks/agent-world` (or `<workspace>/.openclaw/hooks/agent-world`) so `handler.ts` can locate `bridge.py`:

```bash
mkdir -p ~/.openclaw/hooks
ln -s /path/to/raspy/adapters/openclaw ~/.openclaw/hooks/agent-world
```

If you copy `handler.ts` without symlinking, set `AGENT_WORLD_REPO=/path/to/raspy` (or `AGENT_WORLD_OPENCLAW_BRIDGE=/path/to/raspy/adapters/openclaw/bridge.py`).

For live tool-level events (`read`, `write`, `edit`, `exec`, etc.), run the optional Gateway WebSocket daemon:

```bash
python3 /path/to/raspy/adapters/openclaw/gateway_bridge.py
```
