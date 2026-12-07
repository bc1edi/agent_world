---
description: Attiva o disattiva gli hook di agent_world verso il Raspberry Pi (on, off, toggle, status)
argument-hint: "[on|off|toggle|status]"
allowed-tools: Bash(aw-hook:*)
---

Esegui il comando di controllo degli hook di agent_world in base all'argomento passato (`$ARGUMENTS`):
- Se `$ARGUMENTS` è vuoto, esegui `aw-hook toggle`.
- Se `$ARGUMENTS` è `on`, `off`, `toggle` o `status`, esegui `aw-hook $ARGUMENTS`.

Esegui subito il comando con Bash e rispondi con una sola riga che riporta lo stato attuale (`agent-world hooks: ON` oppure `agent-world hooks: OFF`).
