# Script Tutorial e Lezione Tecnica: agent_world v0.1.0

Guida completa in lingua italiana per la produzione di un video tutorial tecnico della durata di 15-20 minuti sullo sviluppo e l'architettura di agent_world v0.1.0.

## Informazioni Generali per la Produzione

- **Titolo Suggerito**: *Come ho costruito un mondo virtuale 2D per agenti IA su Raspberry Pi: Architettura, Protocollo v2 e Game Feel*
- **Concetto Miniatura**: Schermo diviso in due parti. A sinistra la vecchia versione statica monocromatica, a destra la nuova versione v0.1.0 con stanze dettagliate, finestre con pioggia, mappa isometrica e molteplici agenti attivi. Riferimento visivo: `docs/v0.1-build-log/visuals/v01_before_after.png`.

---

## Capitolo 0: Hook e Presentazione del Prima e Dopo

- **Durata Stimata**: 1 minuto e 30 secondi
- **Cosa Mostrare a Schermo**: 
  - `docs/v0.1-build-log/visuals/v01_before_after.png`
  - `docs/v0.1-build-log/visuals/v01_demo_transitions.mp4`
- **Punti Chiave da Spiegare**:
  - Il passaggio da una visualizzazione flat rudimentale a un motore di simulazione multi-agente completo.
  - Come mantenere il rendering fluido su hardware limitato come il Raspberry Pi 4 senza superare il budget di 50 millisecondi per fotogramma.
- **Traccia Parlata**:
  Benvenuti in questo approfondimento tecnico. Oggi vediamo come siamo passati da un prototipo di base per visualizzare l'attività dei modelli linguistici a un vero e proprio micromondo virtuale interattivo. Vedremo l'architettura a sotto-agenti, il protocollo di comunicazione unificato e come implementare transizioni fluide in Python puro con NumPy.

---

## Capitolo 1: Diagnosi della v0.0 e Necessità del Refactor

- **Durata Stimata**: 2 minuti
- **Cosa Mostrare a Schermo**:
  - `docs/v0.1-build-log/visuals/v00_baseline_street.png`
  - `docs/v0.1-build-log/visuals/v00_baseline_room_cinema.png`
- **Punti Chiave da Spiegare**:
  - Limiti del codice precedente: script monolitico di oltre 1800 righe in `pi/world.py`.
  - Mancanza di supporto per più agenti simultanei e assenza di feedback visivo sullo stato delle operazioni di IA.
  - Perchè un refactor modulare era obbligatorio prima di aggiungere nuove feature.
- **Traccia Parlata**:
  Nella versione iniziale, tutto il codice risiedeva in un unico file monolitico. Funzionava per un singolo agente, ma non scalava. Prima di aggiungere stanze uniche, transizioni e supporto universale, abbiamo dovuto separare nettamente la logica di rete, il rendering delle stanze, la gestione dei cast e i sistemi di output.

---

## Capitolo 2: Sviluppo Multi-Agente per Difficoltà e Budget Token

- **Durata Stimata**: 2 minuti e 30 secondi
- **Cosa Mostrare a Schermo**:
  - `docs/v0.1-build-log/WORKFLOW_TIMELINE.md`
- **Punti Chiave da Spiegare**:
  - Suddivisione del carico di lavoro tra differenti livelli di modello (`inherit`, `flash`, `flash_lite`).
  - Assegnazione dei moduli complessi al modello principale e dei componenti ripetitivi o di interfaccia a sotto-agenti agili.
  - Garanzia di zero sovrapposizioni sui file per lavorare in parallelo senza conflitti.
- **Traccia Parlata**:
  Per completare questo aggiornamento in tempi rapidi, abbiamo utilizzato un approccio orchestrato. I moduli geometrici più complessi sono stati gestiti dal modello principale con livello di inherit, mentre i componenti di protocollo, gli adattatori e la suite di test sono stati assegnati a sotto-agenti dedicati con livelli ottimizzati, evitando qualsiasi conflitto sui file sorgente.

---

## Capitolo 3: Protocollo v2 e Supporto Universale per gli Agenti

- **Durata Stimata**: 3 minuti
- **Cosa Mostrare a Schermo**:
  - `hooks/world_common.py`
  - `adapters/gemini.py`
  - `adapters/claude.py`
  - `tools/setup_adapters.py`
- **Punti Chiave da Spiegare**:
  - Come il Protocollo v2 standardizza i messaggi inviati via UDP sulla porta 9999.
  - La sanificazione automatica della privacy per rimuovere chiavi API, token e percorsi assoluti personali.
  - La gestione dei vincoli specifici dei diversi strumenti (ad esempio il contratto strict JSON su stdout per Gemini CLI e il doppio canale stdin/argv per Codex).
- **Traccia Parlata**:
  Il cuore della comunicazione è il Protocollo v2. Ogni strumento di IA invia pacchetti UDP strutturati. Abbiamo implementato un modulo di sanificazione centralizzato che rimuove automaticamente qualsiasi informazione sensibile prima che venga trasmessa al motore di rendering o registrata nei log. Supportiamo Claude, Gemini, Codex, OpenCode, OpenClaw, Hermes e qualsiasi modello locale tramite Ollama.

---

## Capitolo 4: Interni Unici per Edificio e Finestre Meteo Live

- **Durata Stimata**: 3 minuti
- **Cosa Mostrare a Schermo**:
  - `docs/v0.1-build-log/visuals/v01_room_archetypes_day.png`
  - `docs/v0.1-build-log/visuals/v01_room_archetypes_night_rain.png`
  - `pi/rooms.py`
- **Punti Chiave da Spiegare**:
  - I dieci archetipi di edifici (residenziale, ufficio, server room, laboratorio, biblioteca, cinema, caffè, laboratorio artigianale, caveau, attico).
  - La generazione procedurale dei pavimenti, dei rack, delle librerie e dei proiettori in base al ruolo semantico.
  - Le finestre meteo live con sovrapposizione di pioggia e illuminazione notturna ottimizzate per Raspberry Pi 4.
- **Traccia Parlata**:
  In v0.1.0 ogni stanza riflette la sua funzione. Abbiamo creato dieci archetipi distinti, dalle sale server illuminate da LED lampeggianti alle biblioteche con scaffali dettagliati. Il sistema calcola anche le condizioni atmosferiche in tempo reale, inserendo effetti di pioggia e variazioni di luce giorno-notte con un impatto minimo sulle prestazioni grazie al caching dei pattern grafici.

---

## Capitolo 5: Game Feel e Transizioni con NumPy

- **Durata Stimata**: 2 minuti e 30 secondi
- **Cosa Mostrare a Schermo**:
  - `docs/v0.1-build-log/visuals/v01_demo_transitions.mp4`
  - `docs/v0.1-build-log/visuals/v01_interactions_sheet.png`
  - `pi/transitions.py`
- **Punti Chiave da Spiegare**:
  - L'ispirazione tratta da giochi come Celeste e Starbound per il game feel e le animazioni dei mobili.
  - L'uso di maschere NumPy pre-calcolate per transizioni di porta fulminee (iris, shutter, elevator, teleport, focus) inferiori a un millisecondo.
  - La gestione della telecamera fluida con anticipazione (look-ahead) e scuotimento controllato.
- **Traccia Parlata**:
  Per dare un'anima viva al mondo virtuale, ci siamo ispirati ai classici pixel art indipendenti. Le transizioni tra le stanze utilizzano maschere matriciali pre-calcolate con NumPy, garantendo cambi di scena fluidi in meno di un millisecondo. Anche le interazioni con i mobili, come sedersi a una scrivania o interagire con un terminale, sono animate fotogramma per fotogramma.

---

## Capitolo 6: Mappa Città 2.0 e Anteprima OBS / Browser

- **Durata Stimata**: 2 minuti
- **Cosa Mostrare a Schermo**:
  - `docs/v0.1-build-log/visuals/v01_citymap_flat_vs_iso.png`
  - `pi/citymap.py`
  - `pi/output.py`
- **Punti Chiave da Spiegare**:
  - Il confronto tra la vista piatta e la nuova vista isometrica 2.5D con ordinamento topologico dei prismi degli edifici.
  - La visualizzazione dei percorsi e dei puntatori dei molteplici agenti attivi sulla mappa generale.
  - Come utilizzare il writer MJPEG per trasmettere il flusso video direttamente in OBS o nel browser senza bisogno di un display fisico collegato al Raspberry Pi.
- **Traccia Parlata**:
  La mappa della città si evolve con una vista isometrica a 2.5D che ordina i prismi degli edifici in base alla profondità spaziale. Possiamo monitorare contemporaneamente tutti gli agenti in movimento con le loro tracce colorate. E grazie al supporto per lo streaming MJPEG, potete seguire l'intera simulazione via browser o integrarla direttamente in OBS Studio.

---

## Capitolo 7: Audit Privacy, QA e Installazione v0.1.0

- **Durata Stimata**: 1 minuto e 30 secondi
- **Cosa Mostrare a Schermo**:
  - `docs/v0.1-build-log/benchmark_v01.json`
  - `tools/setup_adapters.py`
- **Punti Chiave da Spiegare**:
  - I risultati dei test di sicurezza su 11 adattatori con zero fughe di dati sensibili rilevate su 36 pacchetti di test.
  - I benchmark finali: meno di 1.5 millisecondi per frame sotto carico pesante, con oltre l'88% di margine sul budget del Raspberry Pi 4.
  - Come installare e configurare l'ambiente con lo script di setup automatico.
- **Traccia Parlata**:
  Prima del rilascio, la suite di QA ha verificato undici adattatori differenti con test di fuzzing e audit sulla privacy, confermando l'assoluta assenza di fughe di dati. Con un carico medio di appena 1.49 millisecondi per frame nello scenario più pesante, il sistema opera con un margine dell'88% sul Raspberry Pi 4. Trovate tutti i dettagli di installazione e gli script nella documentazione del repository. Buon coding!
