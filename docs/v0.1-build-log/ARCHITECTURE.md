# Riferimento Architetturale di agent_world v0.1.0

Questo documento descrive l'architettura tecnica di agent_world v0.1.0 attraverso diagrammi e specifiche dei componenti chiave.

## 1. Pipeline di Eventi Multi-Agente

Il diagramma seguente mostra il flusso di ricezione, sanificazione e smistamento degli eventi inviati dai vari agenti e modelli di IA verso il motore di rendering.

```mermaid
flowchart LR
    subgraph Agents ["Agenti e CLI di IA"]
        direction TB
        A1["Claude Code"]
        A2["Gemini CLI"]
        A3["Codex CLI"]
        A4["OpenCode"]
        A5["OpenClaw"]
        A6["Hermes"]
        A7["Ollama / Local"]
        A8["Universal Bridge"]
    end

    subgraph Sanitization ["Protocollo v2 e Sicurezza"]
        direction TB
        S1["adapters/"]
        S2["privacy.py"]
        S3["world_common.py"]
    end

    subgraph Core ["Motore di Gioco"]
        direction TB
        C1["UDP Port 9999"]
        C2["pi/world.py"]
        C3["pi/cast.py"]
    end

    subgraph Output ["Sistemi di Visualizzazione"]
        direction TB
        O1["/dev/fb1 (Display TFT)"]
        O2["MJPEG / Browser / OBS"]
    end

    Agents --> Sanitization
    Sanitization --> Core
    Core --> Output
```

## 2. Albero di Erededitarietà e Variazione delle Stanze

La struttura degli interni gestisce dieci archetipi di edifici, cinque ruoli semantici e la variazione dinamica legata ai piani e alle condizioni meteorologiche.

```mermaid
flowchart TD
    Root["map.json Root Archetype"] --> Archetypes
    
    subgraph Archetypes ["10 Archetipi di Edifici"]
        direction LR
        T1["Residential"]
        T2["Office"]
        T3["ServerRoom"]
        T4["Laboratory"]
        T5["Library"]
        T6["Cinema"]
        T7["Cafe"]
        T8["Workshop"]
        T9["Vault"]
        T10["Penthouse"]
    end

    Archetypes --> Roles

    subgraph Roles ["5 Ruoli Semantici Subfolder"]
        direction LR
        R1["Lounge / Rest"]
        R2["Terminal / Work"]
        R3["Storage / Rack"]
        R4["Archive / Books"]
        R5["Screen / Projector"]
    end

    Roles --> Layers

    subgraph Layers ["Strati e Finestre Meteo"]
        direction TB
        L1["Depth Floors F1 .. F4+"]
        L2["Skylight Scaling"]
        L3["CRC32 Visual Fingerprint"]
        L4["Live Day/Night & Rain Overlay"]
    end
```

## 3. Macchina a Stati per Transizioni e Porte

Il sistema di transizione gestisce l'apertura delle porte, l'applicazione di maschere visive pre-calcolate e il cambio di scena in tempo reale.

```mermaid
stateDiagram-v2
    [*] --> Idle
    Idle --> DoorOpen : Interazione / Ingresso
    DoorOpen --> StepIn : Animazione Apertura Porta
    StepIn --> ClosingWipe : Trigger Maschera (iris / shutter / elevator / teleport / focus)
    ClosingWipe --> SceneSwap : Sostituzione Contenuto Stanza
    SceneSwap --> OpeningWipe : Rimozione Maschera
    OpeningWipe --> StepOut : Uscita Agente
    StepOut --> Idle : Ritorno allo Stato Normale
```

## 4. Grafico di Orchestrazione del Build Multi-Agente

Il piano di sviluppo è stato eseguito suddividendo i compiti tra il coordinatore e sotto-agenti dedicati su differenti livelli di modello.

```mermaid
flowchart TD
    Coord["Coordinatore (Tier Inherit)"] --> P1
    Coord --> P2
    Coord --> P3
    Coord --> P4
    Coord --> P5
    Coord --> P6

    subgraph P1 ["Phase 1: Fondamenta"]
        direction LR
        A1["Subagent 1A: Protocol v2 (Flash)"]
        A2["Subagent 1B: Agent Identities (Flash)"]
        A3["Subagent 1C: HUD & Output (Flash)"]
    end

    subgraph P2 ["Phase 2: Adattatori"]
        direction LR
        B1["Subagent 2A: Claude/Gemini/Codex (Flash)"]
        B2["Subagent 2B: OpenCode/OpenClaw/Hermes (Flash)"]
        B3["Subagent 2C: Local/Universal/Setup (Flash)"]
    end

    subgraph P3 ["Phase 3: Interni e Meteo"]
        C1["Subagent 3: Rooms & Windows (Inherit)"]
    end

    subgraph P4 ["Phase 4: Transizioni e Motore"]
        direction LR
        D1["Subagent 4A: Transitions (Inherit)"]
        D2["Subagent 4B: Engine Integration (Inherit)"]
    end

    subgraph P5 ["Phase 5: Mappa e Replay"]
        direction LR
        E1["Subagent 5A: Isometric Citymap (Inherit)"]
        E2["Subagent 5B: Record/Replay v2 (Flash)"]
    end

    subgraph P6 ["Phase 6: QA e Visuals"]
        direction LR
        F1["Subagent 6A: QA Suite & Privacy (Flash)"]
        F2["Subagent 6B: Visual Assets & MP4 (Flash)"]
    end
