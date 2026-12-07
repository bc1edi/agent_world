#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
repo="$(dirname "$here")"
mkdir -p "$HOME/.config/systemd/user"
sed "s|@REPO@|$repo|" "$here/agent-world-map.service" > "$HOME/.config/systemd/user/agent-world-map.service"
cp "$here/agent-world-map.timer" "$HOME/.config/systemd/user/"
systemctl --user daemon-reload
systemctl --user enable --now agent-world-map.timer
systemctl --user list-timers agent-world-map.timer --no-pager
