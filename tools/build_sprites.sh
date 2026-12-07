#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
source_dir="${1:-$HOME/Scrivania/FAKTOTUM_project/edi.md/assets/sprites}"
output_dir="$here/../pi/sprites"
mkdir -p "$output_dir"
python3 -I "$here/svg_to_png.py" "$source_dir/crew-edi.svg" "$output_dir/edi-stand.png"
python3 -I "$here/svg_to_png.py" "$source_dir/edi-fallen.svg" "$output_dir/edi-fallen.png"
python3 -I "$here/make_walk_frames.py" "$output_dir/edi-stand.png" "$output_dir/edi-walk.png"
ls -l "$output_dir"
