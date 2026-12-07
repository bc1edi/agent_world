# agent world

![agent world — a tiny pixel-art city on your desk](clips/github-cover.png)

agent world turns the work of your coding agents into a tiny pixel-art city on a 3.5" screen.
Your home folder is the street. Every folder is a room, every subfolder is a door, and every file
is a piece of furniture. When an agent reads, edits or runs something, its character walks
to that spot. Each sub agent shows up as its own creature, and when a test fails or a
commit lands, you see it happen in the room.

It runs on a Raspberry Pi with a small SPI display, next to the computer where the agents work.
Nothing in it calls an AI model: it only listens to events the agent already produces.

## How it works

```
 computer / local environment                     Raspberry Pi
 ────────────────────────────                     ────────────
 Agents (Claude, Gemini, Ollama...) ──adapters──> pi/world.py ──> /dev/fb1
                                                           ▲
 pc/cartographer.py ──(every 30 min, scp map.json)────────┘
```

- Adapters translate agent hooks and local events into small JSON messages (state, activity, cleaned-up path, sub agent start and stop, commit, push, test results, files created or deleted) and send them over UDP. They never send file contents or prompts.
- `pc/cartographer.py` walks your home folder and writes `map.json`: folder names, sizes, ages, content types and the 30 most recent file names per folder. A systemd user timer sends it to the Pi.
- `pi/world.py` draws the world at about 20 frames per second and writes only the screen rows that changed straight to the framebuffer. On a Pi 4 it uses roughly 25 to 45% of one core.

## Agent Support Matrix

| Agent | Integration | Adapter File |
|---|---|---|
| Claude Code | Hook script | `hooks/world_notify.py` |
| Gemini CLI | Event callback | `adapters/gemini_cli.py` |
| Codex CLI | Event hook | `adapters/codex_cli.py` |
| OpenCode | Bridge hook | `adapters/opencode.py` |
| OpenClaw | Socket hook | `adapters/openclaw.py` |
| Hermes Agent | Event stream | `adapters/hermes.py` |
| Local Models (Ollama, llama.cpp, LM Studio, vLLM) | Local proxy / watcher | `adapters/local_proxy.py`, `adapters/ollama_watch.py` |
| Custom CLI / Agent | Universal Bridge API (`POST /event`) | `adapters/universal_bridge.py`, `adapters/wrap.py` |

## What you see

| In the world | In your computer |
|---|---|
| Street with buildings | your home folder |
| Room (10 building-styled archetypes) | any folder, at any depth |
| Door (animated iris, shutter, elevator, hologram) | a subfolder (padlocked if private) |
| Furniture: desk, bookshelf, easel, speakers… | a file, by type |
| Hologram that turns solid | a file or folder just created |
| Fire and a pile of ash | a file or folder just deleted |
| Bird, robot, alien, person, fox | sub agents: Explore, Plan, web research, general purpose, other |
| Dinosaur | a sub agent busy for a long time |
| Confetti, fireworks, rocket, smoke | tests passed, commit, push, a failed step |
| Furniture interaction FX | read, edit, search, shell, web, think, wait, error |
| City Map 2.0 (Flat & Isometric views) | multi-agent live pins and movement trails |

When no session is active, the screen alternates between a map of the whole home and a stroll
down the street. The sky follows the real sunrise and sunset, live weather/sky windows come from
[Open-Meteo](https://open-meteo.com/), and floor badges (F1 to F4+ skylight) indicate building height.

## What you need

- A Raspberry Pi (tested on a Pi 4) with Python 3, Pillow and numpy.
- A 480×320 display exposed as a framebuffer. I use a 3.5" ILI9486 SPI screen on `/dev/fb1`.
  Other sizes need changes in `pi/world.py`.
- On the computer: Python 3, active coding agents, and SSH access to the Pi with a key.
- Optional output backends: `/dev/fb1` (default), browser/OBS preview (`AGENT_WORLD_OUTPUT=mjpeg`, serving `http://127.0.0.1:8080`), or `AGENT_WORLD_OUTPUT=null`. Opt-in debug mode via `AGENT_WORLD_DEBUG=1`.
- Optional, for offline preview videos and the GitHub cover: ffmpeg, and Playwright for the cover.

## Install

### 1. On the Raspberry Pi

```bash
sudo apt install python3-pil python3-numpy
mkdir -p ~/agent_world
```

From the computer, copy the engine:

```bash
scp -r pi/*.py pi/agent-world.service pi/profiles pi/sprites pi/scenery pi@raspberrypi.local:agent_world/
```

Then on the Pi, install the service. `pi/agent-world.service` assumes the user `pi` and the folder
`/home/pi/agent_world`; edit it if yours differ.

```bash
sudo cp ~/agent_world/agent-world.service /etc/systemd/system/
sudo systemctl enable --now agent-world
```

For sunrise, sunset and weather, create `~/agent_world/location.json` like
`pi/location.example.json`.

### 2. Setup Profiles and Adapters

The shared default profile is located at `pi/profiles/multi.json` (with backwards-compatible support for `claude.json`). Quick setup and validation can be run via:

```bash
python3 tools/setup_adapters.py --dry-run
python3 tools/setup_adapters.py --apply
```

Put your own addresses in `pi/profiles/multi.local.json`, which overrides any key and is never committed:

```json
{
  "host": "192.168.1.50",
  "allowed_senders": ["127.0.0.1", "192.168.1.20"],
  "ssh": "pi@192.168.1.50"
}
```

`host` is the Pi as seen from the computer, `allowed_senders` are the addresses the Pi accepts
messages from (your computer), and `ssh` is where the cartographer copies the map. Copy the same
file to `~/agent_world/profiles/` on the Pi.

### 3. Hooks and Adapters

Merge agent hooks or configure adapters for your specific agent suite (such as Claude Code hooks in `hooks/settings-hooks.json` or universal bridge endpoints).

### 4. The map

```bash
cp pc/privacy.example.json pc/privacy.json   # then edit it
python3 pc/cartographer.py --send            # one run by hand
pc/install-timer.sh                          # then every 30 minutes
```

## Privacy

The world is meant to sit on your desk, so it shows names, not contents. A few rules are built in:

- Hidden folders (starting with a dot) and anything in `skipped_names` never appear.
- Files that look like secrets (`.env`, keys, certificates, wallets, tokens, long random names)
  show up as protected files, whatever their real name is.
- Folders such as `secrets`, `keys`, `.ssh` or `wallet` become locked safes with nothing inside.
- `pc/privacy.json` lets you add your own: `hidden_names` become a closed private door,
  `vault_names` a locked safe.
- Commands are never sent, only what they did (a commit, a push, tests passed or failed).

Your `map.json`, `privacy.json`, `location.json` and `*.local.json` files are in `.gitignore`.

## Make it your world

Everything personal lives in a profile, so you can copy `pi/profiles/multi.json` and change it:

- `protagonist.name` is the label on the map; `protagonist.sprites` is the prefix of the sprite
  files in `pi/sprites`.
- `cast` picks the creature for each kind of sub agent, how fast they walk, and after how many
  seconds a long task turns into the dinosaur.
- `language` is `en` or `it` for the labels on screen and the activity text.
- `root_label` is the name of the street.
- `helpers`, `signals`, `changes` and `multi_agent` switch the extra messages on.

## Verification

Run the test suite and visual generator to verify your setup:

```bash
python3 tools/test_v01_suite.py
python3 tools/generate_v01_visuals.py
```

See [CHANGELOG.md](CHANGELOG.md) and [docs/v0.1-build-log/](docs/v0.1-build-log/) for detailed release notes and benchmark reports.

## Credits

- City art: [Warped City](https://ansimuz.itch.io/warped-city) by Luis Zuno (Ansimuz), CC0.
  Only the pieces in `pi/scenery/warped` are included.
- Weather: [Open-Meteo](https://open-meteo.com/).
- Characters, rooms and effects: drawn in code for this project.

## License

MIT, see [LICENSE](LICENSE).
