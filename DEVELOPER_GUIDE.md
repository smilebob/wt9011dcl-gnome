# Guide Développeur Avancé & Référence Technique Exhaustive
## `wt9011dcl-gnome` — Moniteur WitMotion WT9011DCL-BT5.0 & Moteur de Locomotion Équine

Ce manuel technique s'adresse aux développeurs Python/GTK4, ingénieurs traitement du signal et développeurs embarqués souhaitant comprendre, maintenir, tester ou étendre `wt9011dcl-gnome` et son relais matériel ESP32.

---

## Table des Matières
1. [Architecture Globale, Threading & Flux de Données](#1-architecture-globale-threading--flux-de-données)
2. [Arborescence Exhaustive du Dépôt](#2-arborescence-exhaustive-du-dépôt)
3. [Couche d'Acquisition (`TelemetrySource`), Parseur WitMotion & Enregistreur Asynchrone](#3-couche-dacquisition-telemetrysource-parseur-witmotion--enregistreur-asynchrone)
4. [Protocole Réseau UDP ESP32 & Firmware Embarqué (`firmware/esp32_relay/`)](#4-protocole-réseau-udp-esp32--firmware-embarqué-firmwareesp32_relay)
5. [Fondements Mathématiques & Pipeline DSP Équin (`src/equine/`)](#5-fondements-mathématiques--pipeline-dsp-équin-srcequine)
6. [Référence Complète `DSPConfig` & Calibration Terrain](#6-référence-complète-dspconfig--calibration-terrain)
7. [Persistance Locale SQLite (`src/storage/horse_store.py`)](#7-persistance-locale-sqlite-srcstoragehorse_storepy)
8. [Interface GTK4 / Libadwaita, Mode Coach & 3 Moteurs Cairo Natifs](#8-interface-gtk4--libadwaita-mode-coach--3-moteurs-cairo-natifs)
9. [Stratégie de Tests, Qualité & CI Locale](#9-stratégie-de-tests-qualité--ci-locale)
10. [Guide d'Extension & Feuille de Route v2](#10-guide-dextension--feuille-de-route-v2)
11. [Dépannage Développeur & Commandes de Diagnostic](#11-dépannage-développeur--commandes-de-diagnostic)

---

## 1. Architecture Globale, Threading & Flux de Données

L'application sépare strictement **quatre domaines d'exécution** afin qu'aucune opération d'affichage GTK4 ou d'I/O disque ne provoque de perte de trames dans le pipeline biomécanique :

```mermaid
flowchart TD
    subgraph Acquisition["Threads d'Acquisition (Sans écrasement UI)"]
        BLE["BLEManager (thread asyncio Bleak)"]
        UDP["ESP32UDPSource (thread socket UDP 5555 + thread heartbeat)"]
        CSV["CSVReplaySource (thread lecture CSV)"]
        SIM["SensorSimulator (GLib timeout 50 Hz)"]
    end

    subgraph Parsing["Décodage & Filtrage IMU"]
        PAR["WitMotionParser (is_imu_frame=True sur 0x61/0x51/0x52)"]
    end

    BLE --> PAR
    UDP --> PAR
    PAR -->|SensorData lossless| TAP["MainWindow._on_lossless_sample()"]
    CSV -->|SensorData lossless| TAP
    SIM -->|SensorData| TAP

    subgraph Workers["Threads Workers Dédiés"]
        REC["DataRecorder (queue.Queue + thread csv-recorder-writer)"]
        DSP["EquineLocomotionEngine (queue.Queue(512) + thread equine-dsp-worker)"]
        DB["HorseStore (SQLite equine.db, thread-safe Lock)"]
    end

    TAP -->|put_nowait O(1)| REC
    TAP -->|put_nowait O(1)| DSP
    DSP -->|Fin de séance| DB

    subgraph UI["Thread Principal GTK4 / Libadwaita"]
        COACH["CoachView (8 Hz via GLib.idle_add)"]
        TECH["7 Vues Techniques (Dashboard, Cairo 60FPS, 3D, Boussole, Scanner, Rec, Aide)"]
    end

    DSP -->|LocomotionSnapshot| COACH
    BLE -->|Décimé GLib.idle_add| TECH
    UDP -->|Décimé GLib.idle_add| TECH
    CSV -->|Décimé GLib.idle_add| TECH
    SIM --> TECH
```

### Invariants d'architecture
1. **Zéro I/O bloquante sur les threads BLE/UDP** : `DataRecorder.add_sample()` et `EquineLocomotionEngine.enqueue()` effectuent uniquement un `queue.Queue.put_nowait()` en $O(1)$.
2. **Séparation flux sans perte vs flux décimé UI** : `BLEManager._on_parsed_data()` exécute tous les callbacks enregistrés via `register_lossless_callback()` **avant** de mettre à jour `latest_sensor_data` / `GLib.idle_add`.
3. **Filtrage des trames auxiliaires** : les réponses de registres `0x71` (sondage magnétomètre `0x3A` et batterie `0x64` toutes les 2 s) mettent à jour `current_data` avec `is_imu_frame = False` et sont ignorées par le DSP et l'enregistreur CSV afin d'éviter des doublons d'accélération/gyroscope.
4. **Immuabilité inter-threads** : `SensorData` est copié par trame (avec réinitialisation de `seq_num`, `source_ts`, `boot_id`), et `AnatomicalSample`, `LocomotionSnapshot`, `SessionSummary`, `HorseProfile`, `SessionRecord` sont des `@dataclass(frozen=True)`.

---

## 2. Arborescence Exhaustive du Dépôt

```text
wt9011dcl-gnome/
├── main.py                                    # Point d'entrée Adw.Application & actions Gio
├── style.css                                  # Feuille de style Libadwaita + classes .coach-* (WCAG AAA)
├── pyproject.toml                             # Config projet, pytest, coverage, ruff
├── org.gnome.WT9011DCLMonitor.desktop         # Lanceur bureau GNOME
├── README.md                                  # Présentation synthétique
├── DEVELOPER_GUIDE.md                         # Présent manuel développeur exhaustif
├── docs/
│   ├── USER_GUIDE.md                          # Manuel utilisateur exhaustif
│   └── designs/
│       ├── equine-locomotion-monitoring.md    # Document de conception finalisé (EGM)
│       └── archive/                           # Brouillons d'idéation archivés
├── firmware/
│   └── esp32_relay/
│       ├── platformio.ini                     # Cibles esp32-s3-devkitc-1 & esp32-c3-devkitm-1
│       ├── include/secrets.h.example          # Modèle SSID/WPA2 (copier vers secrets.h ignoré)
│       └── src/main.cpp                       # Pont unidirectionnel NimBLE -> SoftAP UDP 5555
├── src/
│   ├── logger.py                              # Journalisation console + ~/.local/share/.../app.log
│   ├── protocol.py                            # WitMotionParser & SensorData
│   ├── telemetry_source.py                    # Interface abstraite TelemetrySource
│   ├── ble_manager.py                         # BLEManager(TelemetrySource) sur Bleak/asyncio
│   ├── esp32_udp_source.py                    # ESP32UDPSource(TelemetrySource) UDP 5555 + dédup
│   ├── csv_replay_source.py                   # CSVReplaySource(TelemetrySource) 1x / max
│   ├── simulator.py                           # SensorSimulator 50 Hz hors-ligne
│   ├── recorder.py                            # DataRecorder asynchrone (queue.Queue + thread)
│   ├── equine/
│   │   ├── __init__.py                        # Exports publics du package DSP
│   │   ├── models.py                          # Enums, AnatomicalSample, DSPConfig, Snapshots
│   │   ├── dsp.py                             # Biquads NumPy + 6 modules DSP
│   │   └── engine.py                          # EquineLocomotionEngine (thread worker)
│   ├── storage/
│   │   ├── __init__.py                        # Exports publics stockage
│   │   └── horse_store.py                     # HorseStore SQLite (2 tables, baseline glissante)
│   └── ui/
│       ├── window.py                          # MainWindow (Adw.ViewStack, routage sources/séances)
│       ├── coach_view.py                      # Vue Mode Coach GTK4 haute lisibilité
│       ├── dashboard.py                       # Cartes numériques instantanées
│       ├── curves_view.py                     # Rendu courbes 60 FPS Cairo natif
│       ├── orientation_view.py                # Rendu 3D isométrique Cairo + NumPy
│       ├── compass_view.py                    # Boussole rotative Cairo
│       ├── scanner_view.py                    # Scanner BLE & commutateur simulation
│       ├── recording_view.py                  # Interface enregistrement CSV manuel
│       └── help_view.py                       # Aide intégrée
└── tests/
    ├── test_acquisition.py                    # Tests protocol, BLEManager, DataRecorder, ESP32 UDP
    ├── test_equine_dsp.py                     # Tests synthétiques des 6 modules DSP + Engine
    ├── test_horse_store.py                    # Tests CRUD SQLite, cascade, isolation, fenêtre 10
    └── test_equine_integration.py             # Test E2E 5+1 séances CSV -> Engine -> HorseStore
```

---

## 3. Couche d'Acquisition (`TelemetrySource`), Parseur WitMotion & Enregistreur Asynchrone

### 3.1. Contrat `TelemetrySource` (`src/telemetry_source.py`)
Toute source implémente :
- `start() -> None` / `stop() -> None`
- `register_lossless_callback(cb: Callable[[SensorData], None]) -> None`
- `unregister_lossless_callback(cb: Callable[[SensorData], None]) -> None`
- `register_status_callback(cb: Callable[[str, str], None]) -> None`

### 3.2. Spécification du Protocole Binaire WitMotion (`src/protocol.py`)
- **Trame BLE par défaut `0x55 0x61` (20 octets)** : 9 × `int16` little-endian (`struct.unpack('<hhhhhhhhh', payload)`):
  - Accélération ($g$) : `raw / 32768.0 * 16.0` (2048 LSB/$g$). Si la norme brute est $< 0{,}05\,g$, le vecteur gravité est reconstruit depuis Roll/Pitch.
  - Gyroscope ($^\circ/\text{s}$) : `raw / 32768.0 * 2000.0` (16,384 LSB/($^\circ/\text{s}$)).
  - Angles d'Euler ($^\circ$) : `raw / 32768.0 * 180.0`.
  - Émet un snapshot avec `is_imu_frame = True`.
- **Réponse registre `0x55 0x71` (20 octets)** : `RegL` = `0x3A` (magnétomètre `raw / 150.0` $\mu\text{T}$), `0x51` (quaternions `raw / 32768.0`), `0x40` (température `raw / 100.0` °C), `0x64` (batterie `raw / 100.0` V). Émet un snapshot avec `is_imu_frame = False`.
- **Trames 11 octets `0x55 0x51..0x54`** (checksum `sum(pkt[:10]) & 0xFF == pkt[10]`) : `is_imu_frame = True` uniquement pour `0x51` (Accel) et `0x52` (Gyro).
- **Commandes d'étalonnage GATT (`src/ble_manager.py`)** :
  - Déverrouillage EEPROM : `FF AA 68 B5 88`
  - Accel à plat : `FF AA 01 01 00` ; Zéro gyro : `FF AA 01 00 00` ; Magnétomètre : `FF AA 01 02 00`
  - Sauvegarde EEPROM : `FF AA 00 00 00`
  - En cas de `INSUFFICIENT_AUTHORIZATION`, `BLEManager.can_write_gatt` passe à `False` et coupe le sondage actif sans interrompre la réception des notifications `0x61`.

### 3.3. Enregistreur CSV Asynchrone (`src/recorder.py`)
- `DataRecorder` conserve exactement les 24 colonnes historiques (`CSV_HEADERS`).
- `add_sample(data)` filtre `is_imu_frame == True` et empile dans `queue.Queue(maxsize=4096)` via `put_nowait`.
- Le thread `csv-recorder-writer` draine par lots et effectue un `flush()` toutes les 50 lignes.
- `stop_recording()` envoie le sentinelle `None`, attend la fin du thread (`join(timeout=5.0)`), flushe et ferme le descripteur fichier.

---

## 4. Protocole Réseau UDP ESP32 & Firmware Embarqué (`firmware/esp32_relay/`)

### 4.1. Découverte Unicast (zéro broadcast 802.11)
- L'ESP32 crée un SoftAP WPA2 (`192.168.4.1`, `WiFi.setSleep(false)`).
- `ESP32UDPSource` envoie un heartbeat de 4 octets (`b"WTHB"`) vers `192.168.4.1:5555` toutes les 2 s.
- L'ESP32 mémorise `peer_ip`/`peer_port` (expiration après 10 s sans heartbeat) et transmet uniquement en **unicast**, évitant la dégradation de débit (1 Mbps) et la mise en tampon DTIM du broadcast Wi-Fi.

### 4.2. Enveloppe Binaire UDP (Port `5555`)
En-tête packé de **19 octets** (`struct '<2sHIQbBB'`, vérifié côté C++ par `static_assert(sizeof(UdpTelemetryHeader) == 19)`) :

| Offset | Champ | Type | Description |
| :--- | :--- | :--- | :--- |
| `0..1` | `magic` | `2s` | `b"WT"` (`0x57 0x54`) |
| `2..3` | `boot_id` | `uint16` LE | Identifiant aléatoire généré au démarrage ESP32 (détecte un reboot) |
| `4..7` | `seq` | `uint32` LE | Numéro de séquence monotone de la trame la plus récente du datagramme |
| `8..15` | `esp_ts_us` | `uint64` LE | Horodatage monotone `esp_timer_get_time()` en microsecondes |
| `16` | `rssi` | `int8` | Niveau RSSI BLE capteur ↔ ESP32 |
| `17` | `frame_count` | `uint8` | Nombre de trames `0x61` embarquées (`1..3`, ordre chronologique ancien→récent) |
| `18` | `frame_len` | `uint8` | Taille fixe d'une trame (`20` octets) |
| `19..` | `payload` | `frame_count * 20 B` | Trames brutes WitMotion `0x55 0x61 ...` |

### 4.3. Redondance Glissante & Déduplication
Chaque datagramme embarque la trame courante `seq` et les $k = 1\text{–}2$ trames précédentes (`seq-2`, `seq-1`, soit 79 octets max par datagramme). `ESP32UDPSource` maintient une fenêtre de déduplication de 64 séquences par `boot_id` : toute perte isolée de 1 à 2 paquets Wi-Fi est récupérée dès le datagramme suivant (~20 ms à 50 Hz) sans retransmission TCP. Un changement de `boot_id` réinitialise la déduplication et incrémente `reboot_count`.

### 4.4. Internes Firmware (`firmware/esp32_relay/src/main.cpp`)
- Utilise `h2zero/NimBLE-Arduino` (scan actif sur noms contenant `WT901` ou `WIT`, abonnement sur `ffe1`/`ffe4`/`fff1`/`ffe9`, reconnexion automatique sur déconnexion).
- L'accès au tampon circulaire de redondance entre le callback NimBLE et le paquet UDP est protégé par `portENTER_CRITICAL(&g_ring_mux)`.
- **Coexistence 2,4 GHz** : l'ESP32-S3 (double-cœur) est recommandé par rapport à l'ESP32-C3 (mono-cœur) pour maintenir simultanément SoftAP + notifications BLE 50 Hz sans timeout de supervision.

---

## 5. Fondements Mathématiques & Pipeline DSP Équin (`src/equine/`)

Tout le DSP est implémenté en **NumPy pur** (zéro dépendance `scipy`) dans `src/equine/dsp.py` et orchestré sur un thread dédié dans `src/equine/engine.py`.

### 5.1. Biquads Butterworth d'Ordre 2 (Transformée Bilinéaire)
Les filtres passe-bas (`biquad_lowpass_coeffs`) et passe-haut (`biquad_highpass_coeffs`) utilisent la forme Direct Form II transposée avec $Q = 1/\sqrt{2}$ et $\omega_0 = 2\pi f_c / f_s$ ($f_c$ borné à $0{,}45 f_s$). Le passe-bande (`0,5–12 Hz`) cascade un passe-haut et un passe-bas sur le signal centré. Les coefficients s'adaptent dynamiquement à la fréquence réelle mesurée $f_s$.

### 5.2. `SignalQualityMonitor`
Sur une fenêtre glissante de 4 s (après grâce de démarrage 1 s) :
- Fréquence effective : $f_s = (N - 1) / (t_{N-1} - t_0)$.
- Taux de perte : somme des trous $(\Delta\text{seq} - 1)$ à `boot_id` constant en mode ESP32 ; en mode BLE/CSV (`seq_num is None`), détection des intervalles $\Delta t > 2{,}5 \cdot \text{median}(\Delta t)$.
- Passe en `SignalState.DEGRADED` si $f_s < 35\text{ Hz}$ ou perte $> 3\,\%$.

### 5.3. `MountingCalibrator` (Repère Cheval & Glissement de Sangle)
Convention de repère anatomique : **`+X` avant, `+Y` gauche, `+Z` haut**.
1. **Calibration à l'arrêt (3 s)** : rejette la fenêtre si $\text{std}(\|a\|) > 0{,}05\,g$. Calcule :
   $$\hat{z} = \frac{\bar{g}}{\|\bar{g}\|}, \quad \hat{x} = \frac{e_x - (e_x \cdot \hat{z})\hat{z}}{\|e_x - (e_x \cdot \hat{z})\hat{z}\|}, \quad \hat{y} = \hat{z} \times \hat{x}, \quad R_0 = \begin{bmatrix}\hat{x}^T \\ \hat{y}^T \\ \hat{z}^T\end{bmatrix}$$
2. **Transformation** : $a_{\text{lin}} = R_{\text{work}} \cdot a_{\text{raw}} - [0, 0, 1]^T$, $\omega_{\text{cheval}} = R_{\text{work}} \cdot \omega_{\text{raw}}$.
3. **Surveillance glissement (`STRAIGHT`)** : angle de dérive $\theta = \arccos(\text{clip}((R_0 \bar{g})_z / \|\bar{g}\|, -1, 1))$. Si $\theta > 7^\circ$ sur 3 segments consécutifs, `slip_detected = True` (exclut la séance de la référence) et adaptation lente bornée à $15^\circ$ via mélange $R_{\text{blend}} = (1-\alpha)R_{\text{work}} + \alpha R_{\text{target}}$ ré-orthonormalisé par décomposition en valeurs singulières (SVD : $R_{\text{work}} = U V^T$).

### 5.4. `TrackSegmenter`
Filtre passe-bas 0,8 Hz sur $\omega_z$ avec hystérésis : entrée en courbe à $|\omega_z| > 8^\circ/\text{s}$ (`LEFT_TURN` si positif, `RIGHT_TURN` si négatif), retour en `STRAIGHT` à $|\omega_z| < 5^\circ/\text{s}$.

### 5.5. `GaitClassifier`
Fenêtre 2,5 s (pas 0,25 s) sur $a_z'$ filtré passe-bande (`0,5–12 Hz`) :
- `HALT` : $\text{RMS}(a_z') < 0{,}08\,g$.
- Autocorrélation normalisée $r(\tau)$ recherchée sur les foulées $f_0 \in [0{,}65 ; 2{,}5]\text{ Hz}$, et ratio demi-foulée $\rho_{1/2} = r(T/2) / \max(r(T), 10^{-6})$ :
  - `WALK` : $f_0 \in [0{,}7 ; 1{,}2[\text{ Hz}$ et $\text{RMS}(a_z') < 0{,}35\,g$.
  - `TROT` : $f_0 \in [1{,}2 ; 1{,}9]\text{ Hz}$ et $\rho_{1/2} \ge 0{,}65$ (deux battues symétriques par foulée).
  - `CANTER` : $f_0 \in [1{,}6 ; 2{,}4]\text{ Hz}$ et ($\rho_{1/2} < 0{,}55$ ou $\text{RMS}(\omega_y) > 45^\circ/\text{s}$).
- Stabilisation par vote majoritaire sur 3 fenêtres (0,75 s).

### 5.6. `CanterLeadDetector`
Actif après 1,5 s de `CANTER` continu : corrélation croisée normalisée entre $a_z'$ et $a_y'$ (filtrés `0,8–6 Hz`) sur $\tau \in [-T/4, +T/4]$. $\tau_{\text{peak}} > 0 \Rightarrow \text{LEFT}$, $\tau_{\text{peak}} < 0 \Rightarrow \text{RIGHT}$, confiance $= |\rho(\tau_{\text{peak}})|$. Lève `is_counter_canter` si opposé à `TrackContext` avec confiance $\ge 0{,}75$.

### 5.7. `SymmetryAnalyzer`
Sur chaque segment `TROT` + `STRAIGHT` ($\ge 4$ foulées, soit $\ge 8$ pics de $a_z'$ espacés d'au moins $0{,}35\,T$) :
$$SI_{\text{foulée}} = \frac{A_1 - A_2}{\max(|A_1|, |A_2|, 10^{-3})} \in [-1, +1]$$
- Les segments sont classés par main/diagonal précédent (`LEFT_TURN` vs `RIGHT_TURN`). Lorsque les deux sont présents, $SI_{\text{eff}} = \frac{1}{2}(\overline{SI}_G + \overline{SI}_D)$ atténue le biais systématique du trot enlevé. Sinon, `diagonal_bias_unisolated = True` bloque le passage en `ALERT`.
- Z-score historique (dès 5 séances valides) : $z = |SI_{\text{eff}} - \mu| / \max(\sigma, 0{,}03)$. États : `NORMAL` ($z < 1{,}5$), `WARNING` ($1{,}5 \le z \le 2{,}0$), `ALERT` ($z > 2{,}0$ sur $\ge 3$ segments consécutifs).

---

## 6. Référence Complète `DSPConfig` & Calibration Terrain

Tous les seuils sont centralisés dans `DSPConfig` (`src/equine/models.py`) pour permettre le réglage sur données réelles sans toucher à la logique :

| Paramètre | Défaut | Rôle |
| :--- | :--- | :--- |
| `min_sample_rate_hz` / `max_packet_loss_pct` | `35.0` / `3.0` | Seuils de déclenchement `SIGNAL_DEGRADED` |
| `calibration_duration_s` / `calibration_max_std_g` | `3.0` / `0.05` | Durée et rejet de mouvement en calibration statique |
| `girth_slip_threshold_deg` / `girth_adapt_max_deg` | `7.0` / `15.0` | Détection de glissement de sangle et plafond d'adaptation |
| `turn_enter_dps` / `turn_exit_dps` | `8.0` / `5.0` | Hystérésis virage / ligne droite sur $\omega_z$ |
| `trot_autocorr_ratio_min` / `canter_autocorr_ratio_max` | `0.65` / `0.55` | Séparation trot vs galop sur la plage 1,6–1,9 Hz |
| `counter_canter_min_confidence` | `0.75` | Seuil de confiance pour le bandeau `CONTRE-GALOP` |
| `baseline_min_sessions` / `baseline_min_strides` | `5` / `12` | Activation référence et foulées min. pour séance valide |
| `baseline_sigma_floor` | `0.03` | Plancher $\sigma_{\min}$ évitant les faux positifs à faible variance |
| `baseline_warning_z` / `baseline_alert_z` | `1.5` / `2.0` | Seuils statistiques `WARNING` et `ALERT` |

---

## 7. Persistance Locale SQLite (`src/storage/horse_store.py`)

Base stockée dans `$XDG_DATA_HOME/wt9011dcl-gnome/equine.db` (`PRAGMA foreign_keys = ON`, `PRAGMA user_version = 1`), chaque opération fermant explicitement sa connexion via `contextlib.closing` sous verrou `threading.Lock` :
- `horses(id, name UNIQUE, notes, created_at)`
- `sessions(id, horse_id REFERENCES horses(id) ON DELETE CASCADE, started_at, ended_at, source_type, csv_path, stride_count, si_mean, si_std, slip_detected, diagonal_balanced, alert_triggered, valid_for_baseline)`
- Index composite `idx_sessions_horse_baseline(horse_id, valid_for_baseline, started_at DESC)` pour `get_horse_baseline(horse_id, window=10)` (moyenne et écart-type échantillon `ddof=1`).
- **Anti-contamination** : `EquineLocomotionEngine.build_session_summary()` force `valid_for_baseline = False` si `alert_triggered`, `slip_detected`, `not diagonal_balanced`, `stride_count < 12` ou `degraded_pct >= 5.0`.

---

## 8. Interface GTK4 / Libadwaita, Mode Coach, Assistant ESP32 & 3 Moteurs Cairo Natifs

- **`MainWindow` (`src/ui/window.py`)** : gère le cycle de vie de `BLEManager`, `ESP32UDPSource`, `CSVReplaySource`, `SensorSimulator`, `DataRecorder`, `HorseStore` et `EquineLocomotionEngine`. L'onglet initial reste `"dashboard"` ; `"coach"` est accessible dans `Adw.ViewStack` et via `app.goto_coach`.
- **`CoachView` (`src/ui/coach_view.py`)** : widgets GTK4 natifs stylés par `.coach-*` dans `style.css` (polices 28–36 pt, contraste WCAG AAA ≥ 7:1). Les mises à jour DSP passent par `schedule_snapshot_update()` → `GLib.idle_add`.
- **`ESP32SetupWizard` (`src/ui/esp32_wizard.py`)** : fenêtre modale `Adw.Window` linéaire en 5 étapes (`Gtk.Stack`) enregistrée via `Gio.SimpleAction.new("open_esp32_wizard", None)` dans `main.py` (single-instance) et accessible depuis le menu `window.py`, `CoachView` (quand `esp32_udp` est sélectionné) et `HelpView`. Le signal `close-request` interrompt `esptool` (`SIGTERM`) et positionne un drapeau `_closed` sur tous les callbacks `GLib.idle_add`.
- **3 Moteurs Cairo Natifs** :
  - `curves_view.py` : buffer `deque(maxlen=1000)`, échelle dynamique, rendu 60 FPS `cr.line_to` / `cr.stroke`.
  - `orientation_view.py` : projection isométrique 3D avec rotation Tait-Bryan $R = R_z(\psi) R_y(\theta) R_x(\phi)$ vectorisée NumPy, algorithme du peintre et éclairage Lambertien $I = \max(0{,}2, \vec{N} \cdot \vec{L})$.
  - `compass_view.py` : cadran polaire rotatif `cr.rotate(-radians(yaw))`.

---

## 8b. Provisionnement Zéro-CLI ESP32 (`src/esp32_setup/`), NVS v2 & CI `firmware-v*`

Le sous-package `src/esp32_setup/` est partagé à l'identique entre l'assistant GTK4 (`src/ui/esp32_wizard.py`) et la CLI (`python3 -m src.esp32_setup`) :

- **`udev_helper.py` + `resources/99-wt9011-esp32.rules` + `scripts/install_udev_rule.sh`** :
  - Scan pur-Python de `/dev/ttyACM*`/`ttyUSB*` et `/sys/class/tty/*/device` (VIDs `303a`, `10c4`, `1a86`, `0403`).
  - Règles `udev` séparées : `SUBSYSTEM=="usb", ATTR{idVendor}=="<vid>", ENV{ID_MM_DEVICE_IGNORE}="1"` (neutralise `ModemManager`) et `SUBSYSTEM=="tty", ATTRS{idVendor}=="<vid>", TAG+="uaccess"` (accès utilisateur sans relogin `dialout`).
  - Installation en un seul prompt Polkit via `pkexec /bin/sh <abs_path>/scripts/install_udev_rule.sh` (script à chemin fixe sans paramètre résolvant la règle via `dirname "$0"`).
- **`nvs_builder.py`** :
  - Génère le SSID `WT9011-Relay-XXXX` (4 derniers chiffres hex majuscules de la MAC) et un mot de passe WPA2 aléatoire (16 caractères alphanumériques, ≥ 95 bits d'entropie).
  - Enveloppe `esp-idf-nvs-partition-gen` (version 2, taille `0x5000` = 20 Ko) pour produire une partition NVS officielle contenant le namespace `wt9011` (`ssid`, `pass`).
  - `is_board_provisioned(part_header_32b, nvs_page0_4k)` vérifie le magic de table de partitions (`0xaa50`), l'état de page (`ACTIVE`/`FULL`), le bitmap d'entrées 2-bits (`0b10` written) et l'entrée namespace `wt9011` (`ns_index=0`, `type=0x01`).
- **`release_client.py`** :
  - Interroge `https://api.github.com/repos/smilebob/wt9011dcl-gnome/releases` (surchargeable par `WT9011_FIRMWARE_REPO`) et filtre la première release stable dont le tag commence par `firmware-v`.
  - Cache `ETag` (`releases_meta.json`, HTTP 304), gestionnaire de redirection HTTPS limité à la liste blanche (`github.com`, `api.github.com`, `objects.githubusercontent.com`, `release-assets.githubusercontent.com`), vérification SHA-256 via `SHA256SUMS.txt` avant renommage atomique dans `$XDG_CACHE_HOME/wt9011dcl-gnome/firmware/<tag>/`, et repli cache sur HTTP 403 / hors-ligne.
- **`flasher.py`** :
  - `detect_chip(port)` gère un backoff borné (15 s) sur `/dev/ttyACM*` en cas de contention `ModemManager` puis lit `0x8000` (32 octets) et `0x9000` (4096 octets) via `esptool read_flash`.
  - `patch_nvs_into_merged()` injecte la partition NVS à `0x9000` dans `esp32-<s3|c3>-merged.bin` sans mutation ; l'image patchée est écrite dans un fichier temporaire `0600` sous `$XDG_RUNTIME_DIR` (repli `tempfile.gettempdir()`) détruit en `finally`.
  - 3 modes : `setup` (`0x0`, binaire fusionné patché), `update` (`0x10000`, `app.bin`, refuse une carte vierge sans `--force`), `nvs-only` (`0x9000`).
- **`wifi_provisioner.py`** :
  - `wait_for_ssid()` (`nmcli device wifi rescan` + polling), `configure_nmcli_softap()` idempotent (`ipv4.never-default yes`, `connection.autoconnect no`), `connect_existing_softap()` (mode `update` préservant le profil), et `probe_relay_udp()` sur port local éphémère (`WTHB` → `WTOK`).
- **Firmware & CI (`.github/workflows/build-esp32-firmware.yml` + `firmware/esp32_relay/scripts/merge_firmware.py`)** :
  - Table de partitions `min_spiffs.csv` (`nvs` `0x9000` 20 Ko, `otadata` `0xe000`, `app0` `0x10000` 1,9 Mo), `platform = espressif32@6.9.0`, `flash_mode = dio`.
  - `merge_firmware.py` vérifie que `firmware.bin < 90 %` de `app0` et produit `dist/esp32-<s3|c3>-app.bin` et `dist/esp32-<s3|c3>-merged.bin` (`esptool merge_bin` combinant `FLASH_EXTRA_IMAGES` + `0x10000 firmware.bin`).
  - En build `WT9011_RELEASE_BUILD=1`, `main.cpp` exclut `secrets.h`/`secrets.h.example` et reste inactif (`g_unprovisioned = true`) tant que NVS `wt9011` est vide.
  - Le workflow GitHub Actions compile S3/C3, génère `SHA256SUMS.txt`, publie les 5 fichiers en GitHub Release sur push de tag `firmware-v*` et en artefacts de workflow sur `workflow_dispatch`.

---

## 9. Stratégie de Tests, Qualité & CI Locale

```bash
# Compilation syntaxique complète
python3 -m compileall -q main.py src tests

# Suite complète (40 tests unitaires + intégration E2E 5+1 séances)
python3 -m unittest discover -s tests -p "test_*.py" -v

# Si pytest / ruff installés (cf. pyproject.toml)
pytest tests/ --cov=src --cov-report=term-missing
ruff check src/ tests/ main.py

# Compilation firmware ESP32 (si PlatformIO CLI installé)
cd firmware/esp32_relay && pio run
```

| Fichier de test | Périmètre couvert |
| :--- | :--- |
| `tests/test_acquisition.py` | Filtrage `0x61` vs `0x71`, non-fuite métadonnées, dispatch sans perte `BLEManager` sous GTK saturé, concurrence `DataRecorder`, décodage UDP 19 B + redondance $k=2$ + reboot `boot_id` + ACK `WTOK` + boucle UDP localhost. |
| `tests/test_esp32_setup.py` | Génération NVS v2 & contrat binaire `is_board_provisioned`, liste blanche HTTPS + cache `ETag`/304 + SHA-256 + repli HTTP 403, `esptool` mocké (backoff `ModemManager`, fichier `0600`, progression, `SIGTERM`, refus `update` sur carte vierge), `pkexec` unique, `nmcli` idempotent + `connect_existing_softap`, sonde UDP `WTHB`→`WTOK`, CLI `update`. |
| `tests/test_equine_dsp.py` | `SignalQualityMonitor` (`seq_num` & `Δt`), calibration inclinée + rejet mouvement + glissement `> 7°`, hystérésis virages, 4 allures, pied de galop + contre-galop, trot enlevé 1 vs 2 diagonaux + plancher $\sigma_{\min}$ + `WARNING`/`ALERT`, moteur threadé. |
| `tests/test_horse_store.py` | CRUD SQLite, `ON DELETE CASCADE`, isolation multi-chevaux, exclusion `valid_for_baseline=0`, fenêtre glissante 10 séances. |
| `tests/test_equine_integration.py` | Relecture E2E de 5 séances CSV symétriques + 1 asymétrique via `CSVReplaySource` → `EquineLocomotionEngine` → `HorseStore` (0 perte, `LEARNING` → `ALERT`, non-contamination). |

---

## 10. Guide d'Extension & Feuille de Route v2

### Ajouter une nouvelle source d'acquisition
1. Sous-classer `TelemetrySource` dans `src/<ma_source>.py`.
2. Émettre `SensorData(is_imu_frame=True, ...)` vers `_lossless_callbacks` (et facultativement un callback UI décimé `GLib.idle_add`).
3. Enregistrer la source dans `MainWindow.__init__`, `_on_coach_session_toggle` et `SOURCE_KEYS` dans `src/ui/coach_view.py`.

### Feuille de route v2 (mémorisée depuis la conception EGM)
- **Profils capteur sélectionnables par séance** (`50Hz_0x61`, `100Hz_0x61`, `50Hz_0x61_Quat` + décodage 11 octets `0x59` et canal retour UDP `5556` authentifié).
- **Classifieur ML pour le pied de galop** entraîné sur les archives CSV brutes accumulées (objectif `< 5 %` sur pied de galop et contre-galop).
- **Annonces audio en oreillette Bluetooth** pour le coach sans regarder l'écran.
- **Extension multi-capteurs** (migration SQLite `PRAGMA user_version = 2` ajoutant `sensor_id`).

---

## 11. Dépannage Développeur & Commandes de Diagnostic

```bash
# Vérifier les imports GTK4 et la taille exacte de l'en-tête UDP (19 octets)
python3 -c "import src.ui.coach_view, src.ui.window, struct; assert struct.calcsize('<2sHIQbBB') == 19; print('OK')"

# Lancer avec logs temps réel sur stdout
PYTHONUNBUFFERED=1 python3 main.py

# Inspecter la base SQLite locale
sqlite3 ~/.local/share/wt9011dcl-gnome/equine.db "SELECT h.name, COUNT(s.id) AS total, SUM(s.valid_for_baseline) AS valid FROM horses h LEFT JOIN sessions s ON s.horse_id = h.id GROUP BY h.id;"

# Suivre les logs système
tail -f ~/.local/share/wt9011dcl-gnome/app.log
```
