# Cronologia del Workflow v0.1.0

Questo documento descrive la scomposizione e l'esecuzione del piano di sviluppo multi-agente per la versione v0.1.0 di agent_world. Il progetto è stato coordinato suddividendo il lavoro tra sotto-agenti specializzati in base al livello di difficoltà e al budget di token, garantendo la totale assenza di conflitti di file (zero overlap).

## Ripartizione dei Tier e dei Sotto-agenti

Il lavoro è stato organizzato in sei fasi sequenziali e parallele:

- **Tier Alto (`inherit`)**: Affidato al modello principale per i moduli core ad alta complessità geometrica e algoritmica (`pi/rooms.py`, `pi/transitions.py`, `pi/citymap.py`, `pi/world.py`, `pi/cast.py`).
- **Tier Medio (`flash`)**: Affidato a sotto-agenti specializzati per la logica di protocollo, identità visive, HUD, output, adattatori per tutti gli ambienti di IA, suite QA e generazione di asset visivi e video.
- **Tier Leggero (`flash_lite`)**: Dedicato alla stesura della documentazione di rilascio e del pacchetto tutorial.

## Tabella Cronologica delle Fasi

| Fase | Step | Attore | Tier | File Modificati | Descrizione |
|---|---|---|---|---|---|
| **Phase 0** | `baseline-capture` | `coordinator` | `inherit` | `VERSION`, `pi/version.py`, `tools/demo_map.json`, `tools/workflow_logger.py` | Acquisizione baseline v0.0 (screenshot di strada, mappa, stanze) e benchmark di riferimento (0.80 ms/frame). |
| **Phase 1** | `protocol-v2` | `subagent-1A` | `flash` | `hooks/world_common.py`, `pi/profiles/multi.json` | Aggiornamento al Protocollo v2 con sanificazione privacy, rilevamento condiviso di comandi/file e profilo unificato. |
| **Phase 1** | `agent-identities` | `subagent-1B` | `flash` | `pi/agents.py` | Creazione di 8 specifiche di agenti con ricolorazione HSV dei colori primari, accessori in pixel art e etichette a schermo. |
| **Phase 1** | `hud-and-output` | `subagent-1C` | `flash` | `pi/hud.py`, `pi/output.py` | Sviluppo di HUD multi-agente, barre di stato, notifiche a comparsa e gestori di output (`FramebufferWriter`, `MjpegWriter`). |
| **Phase 2** | `adapters-claude-gemini-codex` | `subagent-2A` | `flash` | `adapters/__init__.py`, `adapters/claude.py`, `hooks/world_notify.py`, `adapters/gemini.py`, `adapters/codex.py`, configurazioni | Adattatori per Claude Code, Gemini CLI (output JSON stretto) e Codex CLI (stdin/argv). |
| **Phase 2** | `adapters-opencode-openclaw-hermes` | `subagent-2B` | `flash` | `adapters/opencode/...`, `adapters/openclaw/...`, `adapters/hermes/...` | Plugin TypeScript per OpenCode, gateway WebSocket per OpenClaw e hook di shell per Hermes. |
| **Phase 2** | `adapters-local-universal-setup` | `subagent-2C` | `flash` | `adapters/local_proxy.py`, `ollama_watch.py`, `universal_bridge.py`, `wrap.py`, `tools/setup_adapters.py` | Proxy locale per Ollama/OpenAI, bridge universale, wrapper CLI e script di installazione automatica. |
| **Phase 3** | `styled-rooms-live-windows` | `subagent-3` | `inherit` | `pi/rooms.py` | Dieci archetipi di edifici, cinque ruoli semantici, finestre meteo live (pioggia/notte) e sette animazioni di interazione. |
| **Phase 4** | `transitions-and-camera` | `subagent-4A` | `inherit` | `pi/transitions.py` | Maschere numpy pre-calcolate per transizioni porte (iris, shutter, elevator, teleport, focus), telecamera fluida e particelle. |
| **Phase 4** | `world-engine-integration` | `subagent-4B` | `inherit` | `pi/world.py`, `pi/cast.py` | Integrazione completa nel motore principale; zero regressioni sui test ereditati. |
| **Phase 5** | `citymap-isometric-multiagent` | `subagent-5A` | `inherit` | `pi/citymap.py` | Mappa isometrica 2.5D con ordinamento topologico a prismi, gru, fari e tracciamento multi-agente. |
| **Phase 5** | `record-replay-v2` | `subagent-5B` | `flash` | `tools/record_events.py` | Registrazione e riproduzione eventi v2 con filtri per agente e controllo velocità. |
| **Phase 6** | `qa-privacy-benchmarks` | `subagent-6A` | `flash` | `tools/test_v01_suite.py`, `docs/v0.1-build-log/benchmark_v01.json` | Suite di test, audit privacy su 11 adattatori (36 pacchetti UDP, 0 leak) e test di fuzzing. |
| **Phase 6** | `visual-assets-and-mp4` | `subagent-6B` | `flash` | `tools/generate_v01_visuals.py`, cartella `visuals/` | Generazione di 6 schede visive in PNG e video dimostrativo H.264 di 16 secondi. |
| **Phase 6** | `visual-audit-polish` | `coordinator` | `inherit` | `pi/hud.py`, `pi/world.py`, `pi/rooms.py` | Revisione visiva finale e correzione di tre dettagli di rendering. |

## Analisi dei Benchmark v0.0 vs v0.1

I test di performance sono stati eseguiti su risoluzione nativa 480x320, simulando l'esecuzione su Raspberry Pi 4 (fattore di scala hardware 4.0x rispetto all'host di sviluppo).

| Scenario di Test | Frame Totali | Tempo Totale (ms) | ms per Frame (Host) | FPS Host | ms stimali Pi 4 | Margine Pi 4 (su 50 ms) |
|---|---|---|---|---|---|---|
| **v0.0 Baseline (Strada base)** | 100 | 80.00 | 0.800 ms | 1250.0 | 3.20 ms | 46.80 ms (93.6%) |
| **v1. Strada attiva v0.1** | 100 | 81.06 | 0.810 ms | 1234.3 | 3.24 ms | 46.76 ms (93.5%) |
| **v2. Stanza notte con pioggia** | 100 | 91.20 | 0.911 ms | 1097.2 | 3.65 ms | 46.35 ms (92.7%) |
| **v3. Stress multi-agente pesante** | 100 | 149.41 | 1.493 ms | 669.7 | 5.97 ms | 44.03 ms (88.1%) |
| **v4. Mappa città flat (4 agenti)** | 100 | 36.28 | 0.362 ms | 2761.0 | 1.45 ms | 48.55 ms (97.1%) |
| **v5. Mappa città isometrica 2.5D** | 100 | 54.12 | 0.541 ms | 1847.7 | 2.16 ms | 47.84 ms (95.7%) |

Il carico medio si attesta sotto 1.5 millisecondi per frame anche nello scenario multi-agente più intenso, garantendo un margine superiore all'88% rispetto al budget di 50 millisecondi necessario per i 20 fotogrammi al secondo su Raspberry Pi 4.

## Correzioni della Revisione Visiva

Durante il controllo finale degli screenshot generati, sono stati identificati e corretti tre difetti visivi minori:
1. **Etichette agenti affollate**: Nelle stanze con tre o più agenti contemporanei, le etichette di testo venivano sovrapposte. È stata introdotta una modalità compatta a tre lettere che adatta dinamicamente il posizionamento verticale.
2. **Contrasto dei pavimenti scuri**: Nelle stanze cinema e biblioteca con pavimenti scuri, le tracce e le pillole di navigazione risultavano poco leggibili. È stato aggiunto un contorno ad alto contrasto.
3. **Sovrapposizione orologio e oblò**: Nella stanza cinema, l'orologio a parete si sovrapponeva al proiettore. È stata modificata la griglia di posizionamento dei mobili per separare gli elementi decorativi.
