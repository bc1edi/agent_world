# agent world

![agent world — a tiny pixel-art city on your desk](clips/github-cover.png)

agent world turns the work of your coding agents into a tiny pixel-art city on a 3.5" screen.
Your home folder is the street. Every folder is a room, every subfolder is a door, and every file
is a piece of furniture. When Claude Code reads, edits or runs something, the main character walks
to that spot. Each sub agent it sends out shows up as its own creature, and when a test fails or a
commit lands, you see it happen in the room.

It runs on a Raspberry Pi with a small SPI display, next to the computer where the agents work.
Nothing in it calls an AI model: it only listens to events the agent already produces.

[Watch the teaser](clips/agent-world-teaser.mp4): one Opus main agent and five sub agents build a
small project, recorded through the hooks and replayed inside the game.

## How it works

```
 your computer                                   Raspberry Pi
 ─────────────                                   ────────────
 Claude Code ──hooks──> hooks/world_notify.py ──UDP──> pi/world.py ──> /dev/fb1
                                                          ▲
 pc/cartographer.py ──(every 30 min, scp map.json)────────┘
```

- `hooks/world_notify.py` runs on every Claude Code hook. It turns the event into a small JSON
  message (state, activity, cleaned-up path, sub agent start and stop, commit, push, test results,
  files created or deleted) and sends it over UDP. It never sends file contents or prompts.
- `pc/cartographer.py` walks your home folder and writes `map.json`: folder names, sizes, ages,
  content types and the 30 most recent file names per folder. A systemd user timer sends it to the Pi.
- `pi/world.py` draws the world at about 20 frames per second and writes only the screen rows that
  changed straight to the framebuffer. On a Pi 4 it uses roughly 25 to 45% of one core.

### What you see

| In the world | In your computer |
|---|---|
| Street with buildings | your home folder |
| Room | any folder, at any depth |
| Door | a subfolder (padlocked if private) |
| Furniture: desk, bookshelf, easel, speakers… | a file, by type |
| Hologram that turns solid | a file or folder just created |
| Fire and a pile of ash | a file or folder just deleted |
| Bird, robot, alien, person, fox | sub agents: Explore, Plan, web research, general purpose, other |
| Dinosaur | a sub agent busy for a long time |
| Confetti, fireworks, rocket, smoke | tests passed, commit, push, a failed step |
| Other walking characters | your other Claude Code sessions, when they work in the same place |

When no session is active, the screen alternates between a map of the whole home and a stroll
down the street. The sky follows the real sunrise and sunset, and the weather comes from
[Open-Meteo](https://open-meteo.com/) if you give it a location.

## What you need

- A Raspberry Pi (tested on a Pi 4) with Python 3, Pillow and numpy.
- A 480×320 display exposed as a framebuffer. I use a 3.5" ILI9486 SPI screen on `/dev/fb1`.
  Other sizes need changes in `pi/world.py`.
- On the computer: Python 3, Claude Code, and SSH access to the Pi with a key.
- Optional, for the tools that make videos: ffmpeg, and Playwright for the cover.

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

### 2. Tell both sides where the other is

`pi/profiles/claude.json` holds the shared settings. Put your own addresses in
`pi/profiles/claude.local.json`, which overrides any key and is never committed:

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

### 3. Hooks in Claude Code

Merge `hooks/settings-hooks.json` into `~/.claude/settings.json`, replacing `/path/to/agent_world`
with the folder of this repository. Hooks load when a session starts, so open a new session
afterwards.

### 4. The map

```bash
cp pc/privacy.example.json pc/privacy.json   # then edit it
python3 pc/cartographer.py --send            # one run by hand
pc/installa-timer.sh                         # then every 30 minutes
```

## Privacy

The world is meant to sit on your desk, so it shows names, not contents. A few rules are built in:

- Hidden folders (starting with a dot) and anything in `skipped_names` never appear.
- Files that look like secrets (`.env`, keys, certificates, wallets, tokens, long random names)
  show up as "protected file", whatever their real name is.
- Folders such as `secrets`, `keys`, `.ssh` or `wallet` become locked safes with nothing inside.
- `pc/privacy.json` lets you add your own: `hidden_names` become a closed "private" door,
  `vault_names` a locked safe.
- Commands are never sent, only what they did (a commit, a push, tests passed or failed).

Your `map.json`, `privacy.json`, `location.json` and `*.local.json` files are in `.gitignore`.

## Make it your world

Everything personal lives in a profile, so you can copy `pi/profiles/claude.json` and change it:

- `protagonist.name` is the label on the map; `protagonist.sprites` is the prefix of the sprite
  files in `pi/sprites` (`<prefix>-stand.png`, `-walk.png`, `-type.png`, `-cheer.png`,
  `-scratch.png`, `-back.png`, `-fallen.png`). `tools/build_sprites.sh` and
  `tools/make_walk_frames.py` show how mine were made from SVG.
- `cast` picks the creature for each kind of sub agent, how fast they walk, and after how many
  seconds a long task turns into the dinosaur. `tools/make_creatures.py` draws all of them.
- `language` is `en` or `it` for the labels on screen and the activity text.
- `root_label` is the name of the street.
- `helpers`, `signals` and `changes` switch the extra messages on. Turn on only what the engine on
  your Pi understands; an older engine ignores them safely when they stay off.

The engine works with any agent that can run a command on its events: write an adapter that
builds a neutral event and calls `publish()` in `hooks/world_common.py`.

## The teaser pipeline

The teaser was not screen-recorded. A real session worked in a throwaway disk while its messages
were logged, then the video was rebuilt from the log, frame by frame, with the same engine:

```bash
AGENT_WORLD_ROOT=~/demo-world AGENT_WORLD_PROFILE=demo python3 tools/record_events.py events.jsonl stop &
# … run the Claude Code session inside ~/demo-world, then: touch stop
python3 tools/teaser_agents.py ~/.claude/projects/<session>.jsonl events.agents.json
python3 tools/render_teaser.py events.jsonl teaser.mp4
```

`teaser_agents.py` reads the session transcripts for the model and the order of every sub agent,
so the cards in the video show what really happened. `render_teaser.py` and `make_cover.py` use
the fonts and pixel art of the [edi.md](https://edi.md) site; point `EDIMD_SITE` at your own brand
folder to restyle them. `clips/` holds the teaser, its cover and the log it was made from.

## Testing without the screen

The `tools/test_*.py` and `tools/preview_*.py` scripts import the engine, fake the clock, feed it
messages and save PNGs or MP4s, so you can check a change on any machine with Pillow and numpy.
For example, `python3 tools/preview_changes.py out.mp4` shows files and sub agents appearing as
holograms and burning away.

Code comments are in Italian, since this started as a personal project.

## Credits

- City art: [Warped City](https://ansimuz.itch.io/warped-city) by Luis Zuno (Ansimuz), CC0.
  Only the pieces in `pi/scenery/warped` are included.
- Weather: [Open-Meteo](https://open-meteo.com/).
- Characters, rooms and effects: drawn in code for this project.

## License

MIT, see [LICENSE](LICENSE).
