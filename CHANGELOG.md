# Changelog

All notable changes to agent world will be documented in this file.

## [0.1.0] - 2026-12-07

### Added
- Multi-agent support extending beyond Claude Code to Gemini CLI, Codex CLI, OpenCode, OpenClaw, Hermes Agent, local models (Ollama, llama.cpp, LM Studio, vLLM via `adapters/local_proxy.py` and `adapters/ollama_watch.py`), and custom agents via the Universal Bridge API (`adapters/universal_bridge.py`, `adapters/wrap.py`).
- Agent Support Matrix and shared default profile `pi/profiles/multi.json` with backwards compatibility for `claude.json`.
- Quick setup script `python3 tools/setup_adapters.py` with `--dry-run` and `--apply` flags.
- Ten building-styled room archetypes with semantic subfolder accents, floor badges (F1 to F4+ skylight), and live weather/sky windows.
- Animated doors and spatial transitions: iris, shutter, elevator, hologram fast travel, and focus wipe.
- Smooth look-ahead camera and furniture interaction visual effects (`read`, `edit`, `search`, `shell`, `web`, `think`, `wait`, `error`).
- City Map 2.0 supporting both Flat and Isometric views with multi-agent live pins and movement trails.
- Optional output backends: `/dev/fb1` (default), browser/OBS preview (`AGENT_WORLD_OUTPUT=mjpeg`, serving `http://127.0.0.1:8080`), and `AGENT_WORLD_OUTPUT=null`, with opt-in `AGENT_WORLD_DEBUG=1`.
- Comprehensive test suite (`tools/test_v01_suite.py`) and visual asset generator (`tools/generate_v01_visuals.py`).

### Changed
- Refactored core rendering engine to support asynchronous multi-agent event dispatch and frame-budget optimizations.
- Updated documentation and structure to reflect multi-agent workflows and local model monitoring.

### Performance
Based on benchmark results in `docs/v0.1-build-log/benchmark_v01.json` (target budget 50.0 ms per frame at 20 FPS on Raspberry Pi 4):
- **Street Active**: 0.81 ms per frame on host (estimated Pi 4: 3.24 ms/frame, 93.5% headroom).
- **Room Pi Night Rain Edit**: 0.91 ms per frame on host (estimated Pi 4: 3.65 ms/frame, 92.7% headroom).
- **Heavy Multi-Agent Stress**: 1.49 ms per frame on host (estimated Pi 4: 5.97 ms/frame, 88.1% headroom).
- **City Map Flat (4 Agents)**: 0.36 ms per frame on host (estimated Pi 4: 1.45 ms/frame, 97.1% headroom).
- **City Map Isometric (4 Agents)**: 0.09 ms per frame on host (estimated Pi 4: 0.37 ms/frame, 99.3% headroom).

### Verification
- Privacy audit: 11 adapters audited, 36 UDP packets verified, 0 leaks found (`passed: true`).
- Protocol and fuzz testing: 4 v1 message types tested, 50 fuzz payloads tested, 0 uncaught exceptions (`passed: true`).
- Engine functional checks: 10 archetypes, 5 subfolder roles, 5 transition types, 2 city views, and multiple output backends verified (`passed: true`).

## [0.0.1] - 2026-11-15

### Added
- Initial release of agent world for Raspberry Pi SPI framebuffer display.
- Single-agent support for Claude Code via UDP hooks.
- Cartographer script to map local home directories into pixel-art buildings and rooms.
- Basic sprite animations, weather integration via Open-Meteo, and local privacy filtering.
