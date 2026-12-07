#!/usr/bin/env python3
"""Registra i messaggi degli hook (e le foto del disco demo) con l'orario di ognuno, per rifare il video dopo."""
import json
import os
import socket
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pc"))
import cartographer  # noqa: E402

PORT = 9998
SNAPSHOT_SECONDS = 0.5


def main(output_path, stop_path):
    receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    receiver.bind(("127.0.0.1", PORT))
    receiver.settimeout(0.1)
    last_map, last_snapshot = None, 0.0
    with open(output_path, "w") as log:
        while not Path(stop_path).exists():
            if time.time() - last_snapshot >= SNAPSHOT_SECONDS:
                last_snapshot = time.time()
                streets = cartographer.build_map()["streets"]
                if streets != last_map:
                    last_map = streets
                    log.write(json.dumps({"t": last_snapshot, "map": streets}) + "\n")
            try:
                payload = receiver.recv(65535)
            except socket.timeout:
                continue
            log.write(json.dumps({"t": time.time(), "msg": json.loads(payload)}) + "\n")
            log.flush()


if __name__ == "__main__":
    if not os.environ.get("AGENT_WORLD_ROOT"):
        sys.exit("AGENT_WORLD_ROOT mancante: si registra solo il disco demo")
    main(sys.argv[1], sys.argv[2])
