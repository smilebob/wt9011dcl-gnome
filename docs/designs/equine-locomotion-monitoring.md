# Suivi Temps Réel de la Locomotion Équine dans `wt9011dcl-gnome`

*   **Author:** smilebob
*   **Status:** Proposed (Revised after EGM Review)
*   **Date:** 2026-12-22

--------------------------------------------------------------------------------

## Overview

Ce document décrit l'extension de l'application Linux/GNOME `wt9011dcl-gnome` pour le suivi en temps réel de la locomotion équine par un coach au bord de la carrière. À partir d'un seul capteur inertiel 9-axes WitMotion WT9011DCL-BT5.0 fixé à la sangle (au niveau du sternum du cheval, port USB-C / flèche orienté vers l'avant), le système identifie l'allure (arrêt, pas, trot, galop), la main courante (sens sur la piste et pied de galop) et signale les dérives d'asymétrie par rapport à l'historique propre à chaque cheval. L'acquisition fonctionne indifféremment en **BLE direct avec le PC** (proximité / longe), via un **relais matériel ESP32-C3/S3 strictement unidirectionnel** (pont BLE → Wi-Fi UDP unicast en mode point d'accès) pour couvrir une carrière de 20×60 m, ou en **relecture CSV hors-ligne**.

## The Problem

Aujourd'hui, `wt9011dcl-gnome` affiche des courbes brutes d'accélération, de gyroscope et d'orientation (rendues en GTK4 Cairo) destinées au débogage capteur, avec trois limites pour le coaching équestre :

1. **Aucune interprétation locomotrice** : le coach ne peut pas déduire visuellement, sur des courbes brutes, le pied de galop, les transitions d'allure ou une dérive lente d'asymétrie entre deux séances espacées de plusieurs semaines.
2. **Contrainte de portée BLE et décimation UI** : le BLE direct entre le sternum du cheval et le PC du coach ne couvre pas une carrière de 20×60 m. Par ailleurs, `src/ble_manager.py` écrase les trames intermédiaires avant `GLib.idle_add` lorsque la boucle GTK est chargée, ce qui invalide le calcul de symétrie de foulée et l'enregistrement complet.
3. **Absence de mémoire par cheval et de contexte géométrique** : sans profils multi-chevaux ni séparation entre lignes droites et courbes (où un cheval sain s'incline naturellement vers l'intérieur), les mesures ne sont pas comparables d'une séance à l'autre. De plus, le trot enlevé du cavalier et le glissement progressif de la sangle introduisent des biais qui ressemblent à un déséquilibre du cheval.

La solution proposée découple la source de télémétrie (BLE direct, relais ESP32 UDP, simulateur, relecture CSV) autour d'un flux `SensorData` sans écrasement UI, ajoute un moteur de traitement du signal équin calibré à l'arrêt, stocke un historique local par cheval en SQLite (référence activée après 5 séances valides) et ajoute une vue « Mode Coach » lisible à distance en bord de piste.

## Goals

*   **Acquisition interchangeable sans écrasement UI** : supporter (1) BLE direct PC, (2) flux UDP unicast numéroté/horodaté avec redondance glissante depuis un pont ESP32-C3/S3 en mode SoftAP, (3) simulateur existant, et (4) relecture de fichiers CSV, tous reliés au moteur DSP et à un enregistreur CSV asynchrone avant décimation GTK.
*   **Gestion multi-chevaux et historique local** : créer et sélectionner des profils par cheval dans SQLite, archiver chaque séance (métadonnées + CSV brut) et activer la détection de dérive après **5 séances valides**.
*   **Calibration et contrôle qualité du signal** : calibrer l'orientation du capteur à l'arrêt (3 s) avec convention physique d'orientation sur la sangle (`+X` vers l'avant), surveiller le glissement de sangle en ligne droite (avec adaptation lente bornée de la matrice de travail) et afficher en direct la fréquence réelle et le taux de perte de paquets.
*   **Segmentation géométrique** : distinguer ligne droite, courbe à main gauche et courbe à main droite à partir du gyroscope en lacet.
*   **Indicateurs locomoteurs avec critères vérifiables** :
    *   Allure (arrêt, pas, trot, galop) en régime établi : taux de désaccord `< 5 %` par fenêtre de 1 s (hors fenêtres de transition de 2 s).
    *   Sens de piste en courbe (main gauche / main droite) : taux de désaccord `< 5 %` par fenêtre de 1 s.
    *   Pied de galop (galop à gauche / galop à droite, indépendant du sens de piste pour détecter le contre-galop) : taux de désaccord `< 10 %` en v1 par fenêtre de 1 s, accompagné d'un indice de confiance `[0..1]`.
    *   Dérive d'asymétrie du tronc vs historique du cheval : alerte statistique lorsque l'indice de symétrie au trot en ligne droite s'écarte de plus de `2,0σ` (avec plancher $\sigma_{\min}$) de la référence glissante du cheval, en atténuant le biais du trot enlevé lorsque les deux diagonaux sont observés (ou avertissement explicite sinon).
*   **Lisibilité bord de piste** : fournir une vue « Mode Coach » en widgets GTK4/Libadwaita natifs (police ≥ 28 pt pour les indicateurs principaux, contraste WCAG AAA ≥ 7:1, lisible à 2 m en extérieur) sans altérer les 7 vues techniques existantes.

## Non-Goals

*   **Application mobile Android** : écartée au profit du pont matériel ESP32-C3/S3 et du BLE direct PC.
*   **Configuration dynamique du capteur par profils (100 Hz / quaternions `0x59` / canal retour UDP `5556`)** : reportée à une version ultérieure ; la v1 consomme le flux natif `0x61` (50 Hz par défaut) avec relais ESP32 strictement unidirectionnel.
*   **Diagnostic vétérinaire de boiterie** : l'outil ne diagnostique pas de pathologie et n'attribue pas une asymétrie aux antérieurs plutôt qu'aux postérieurs (limite physique d'un capteur unique au sternum).
*   **Fusion multi-capteurs** : la v1 utilise un seul capteur WT9011DCL.
*   **Synchronisation cloud ou comptes utilisateurs** : stockage exclusivement local sur le PC Linux.
*   **Reconnaissance de figures de dressage ou de sauts d'obstacles** : les sauts et figures serrées sont exclus du calcul de symétrie.

## Open Questions

*   **Question 1 (Protocole de validation terrain)** : Combien de chevaux (ex. 3 à 5) et quelle durée minimale de vidéo synchronisée annotée par le coach seront utilisés pour valider les seuils `< 5 %` (allure, sens de piste) et `< 10 %` (pied de galop) ?

## Critical User Journeys (CUJs)

### CUJ 1 : Démarrage d'une séance en carrière avec relais ESP32

*   **Given** : Le capteur WT9011DCL est fixé à la sangle (sternum, repère `+X` vers l'avant) et allumé ; le pont ESP32-C3/S3 est allumé en mode SoftAP ; le PC du coach est connecté au Wi-Fi de l'ESP32 ; le cheval « Eclipse » dispose déjà de 5 séances valides de référence.
*   **When** : Le coach ouvre `wt9011dcl-gnome`, ouvre l'onglet « Mode Coach », sélectionne « Eclipse » et la source « Relais ESP32 (UDP) », maintient le cheval à l'arrêt 3 secondes pour la calibration, puis démarre la séance.
*   **Then** : L'application envoie un heartbeat UDP vers l'ESP32, affiche l'état de liaison (`Hz`, `% perte`), confirme la calibration, puis met à jour en direct l'allure, le sens de piste, le pied de galop (avec confiance) et la jauge de symétrie par rapport à la référence d'Eclipse, tout en enregistrant chaque trame IMU décodée sur disque sans bloquer le thread d'acquisition.

### CUJ 2 : Détection d'un contre-galop ou d'une dérive d'asymétrie

*   **Given** : Une séance est en cours sur un cheval disposant d'une référence établie (≥ 5 séances valides).
*   **When** : Le cheval part au galop à main gauche sur le pied droit (contre-galop), ou présente en ligne droite au trot une asymétrie de tronc supérieure à `2,0σ` par rapport à sa référence historique sur au moins 3 segments valides consécutifs.
*   **Then** : La vue Coach distingue explicitement « Piste : Gauche » et « Galop : Pied Droit » (bandeau `CONTRE-GALOP`), ou passe la jauge d'asymétrie en état `ALERT` (en indiquant si un glissement de sangle ou un biais de diagonal non isolé est présent).

### CUJ 3 : Travail en longe (BLE direct) ou relecture CSV post-séance

*   **Given** : Le coach travaille un cheval en longe à courte portée (BLE direct PC sans ESP32) ou relit un fichier CSV d'une séance de travail sur le plat enregistrée précédemment.
*   **When** : Il sélectionne la source « BLE direct PC » ou « Relecture CSV » et choisit le profil du cheval.
*   **Then** : Le même pipeline d'analyse locomotrice s'exécute. En longe (travail circulaire sans segments `DROITE`), la vue affiche en direct l'allure, le sens de piste et le pied de galop, et marque la séance `valid_for_baseline = 0` (ne fausse pas la référence ligne droite). Lors d'une séance avec lignes droites au trot sur un cheval ayant moins de 5 séances valides, l'interface affiche `Apprentissage référence (X/5)` et enregistre la séance pour constituer sa référence.

## Technical Plan (Architecture)

### 1. Vue d'ensemble et flux de données

L'architecture sépare quatre couches : **sources `TelemetrySource` émettant `SensorData`**, **enregistrement CSV asynchrone**, **moteur DSP équin (thread dédié)**, et **affichage GTK4 décimé**. La limitation actuelle de `src/ble_manager.py` (écrasement des trames avant `GLib.idle_add`) est levée en dispatchant chaque trame IMU décodée vers une file mémoire non bloquante *avant* la décimation UI.

```text
[WT9011DCL-BT5.0 (Sternum, +X avant)]
      |                     \
      | (BLE direct)         \ (BLE courte portée)
      v                       v
[BLEManager]           [ESP32-C3/S3 SoftAP] --(UDP 5555 unicast + redondance)--> [ESP32UDPSource]
(WitMotionParser)                                                                 (WitMotionParser)
      \                       |                         |                         /
       \             [SensorSimulator]          [CSVReplaySource]                /
        \                     |                         |                       /
         +--------------------+-------------------------+----------------------+
                              v
                 [TelemetrySource Interface] -> émet SensorData (trames IMU primaires uniquement)
                              |
             +----------------+----------------+----------------+
             |                                 |                |
             v                                 v                v
  [DataRecorder Async]            [Queue(maxsize=512)]   [Dispatcher UI décimé]
  (Queue + thread écriture CSV)            |               (GLib.idle_add)
                                           v                    |
                               [EquineLocomotionEngine]         v
                                (thread DSP dédié)     [7 vues techniques existantes]
                                 1. SignalQualityMonitor
                                 2. MountingCalibrator (+X avant, adaptation lente)
                                 3. TrackSegmenter (Droite / Courbe G / D)
                                 4. GaitClassifier (Arrêt / Pas / Trot / Galop)
                                 5. CanterLeadDetector (+ Contre-galop)
                                 6. SymmetryAnalyzer (Trot droite, filtre diagonal, Z-score)
                                           |
                          +----------------+----------------+
                          |                                 |
                          v                                 v
                [HorseStore (SQLite)]          [Dispatcher Coach UI (5-10 Hz)]
                (horses, sessions)                      | (GLib.idle_add)
                                                        v
                                                   [CoachView]
```

### 2. Couche d'acquisition (`TelemetrySource`) et protocole UDP ESP32

*   **Interface `TelemetrySource`** (`src/telemetry_source.py`) : contrat commun émettant directement des `SensorData` (`start()`, `stop()`, `register_lossless_callback(cb: Callable[[SensorData], None])`, `register_status_callback(cb: Callable[[str, str], None])`). Les sources binaires (`BLEManager`, `ESP32UDPSource`) encapsulent chacune leur `WitMotionParser` ; `CSVReplaySource` et `SensorSimulator` émettent directement `SensorData` sans couche `TelemetryPacket` intermédiaire.
*   **Filtrage des trames IMU primaires dans `src/protocol.py`** : `SensorData` reçoit les champs optionnels `seq_num: Optional[int] = None`, `source_ts: Optional[float] = None` et `is_imu_frame: bool = True` (réinitialisés sur chaque nouveau snapshot pour éviter toute fuite d'état). Les trames de registres `0x71` (sondage magnétomètre et batterie toutes les 2 s) mettent à jour `current_data` avec `is_imu_frame = False` : le moteur DSP ne consomme que les trames `is_imu_frame == True` (`0x61`, `0x51`–`0x52`), éliminant tout doublon d'accélération/gyroscope.
*   **Ordre d'exécution BLE (`src/ble_manager.py`)** : `BLEManager` implémente directement `TelemetrySource`. Dans `_on_parsed_data`, tous les callbacks sans perte sont invoqués synchronement sur le thread asyncio BLE **avant** la planification `GLib.idle_add` (sans modifier le comportement existant des vues techniques).
*   **Protocole UDP unidirectionnel ESP32 (`src/esp32_udp_source.py` + `firmware/esp32_relay/`)** :
    *   L'ESP32-C3/S3 (ESP32-S3 double-cœur recommandé pour la coexistence radio 2,4 GHz Wi-Fi + BLE) démarre un SoftAP WPA2 (`WT9011-Relay`, IP fixe `192.168.4.1`) et agit comme client BLE (`NimBLE`) vers le WT9011DCL (`0x61` natif).
    *   **Découverte unicast (zéro broadcast)** : `ESP32UDPSource` envoie un datagramme heartbeat de 4 octets (`b"WTHB"`) vers `192.168.4.1:5555` toutes les 2 s. L'ESP32 mémorise l'IP/port source du dernier heartbeat (timeout 10 s) et y envoie la télémétrie en **unicast**.
    *   **Enveloppe UDP binaire (port `5555`, format `struct` `'<2sHIQbBB'`, en-tête 20 octets)** :
        *   `magic` (`2s` : `b"WT"` = `0x57 0x54`)
        *   `boot_id` (`uint16` aléatoire généré à chaque démarrage ESP32 — détecte un reboot en cours de séance)
        *   `seq` (`uint32` monotone croissant par trame BLE reçue)
        *   `esp_ts_us` (`uint64` horodatage microseconde monotone `esp_timer_get_time()`)
        *   `rssi` (`int8` RSSI BLE capteur↔ESP32)
        *   `frame_count` (`uint8`, `1..3`) — nombre de trames `0x61` embarquées (trame courante `seq` + `k = 1..2` trames précédentes `seq-1`, `seq-2` en redondance glissante, soit ~80 octets total par datagramme, bien sous le MTU Wi-Fi)
        *   `frame_len` (`uint8`, `20`) suivi de `frame_count * 20` octets bruts WitMotion.
    *   `ESP32UDPSource` déduplique par `(boot_id, seq)` : une perte isolée de 1 à 2 datagrammes Wi-Fi est récupérée dès le datagramme suivant (20 ms) sans latence TCP. Aucun canal de commande retour (`5556`) ni DSP n'existe sur l'ESP32 en v1.
*   **Enregistrement CSV asynchrone (`src/recorder.py`)** : `add_sample()` effectue uniquement un `put_nowait` dans une `queue.Queue` interne ; un thread dédié draine et écrit par lots sur disque (avec flush à l'arrêt). Le format de colonnes CSV existant reste inchangé.

### 3. Moteur de traitement du signal équin (`src/equine/`)

Le moteur tourne dans un thread dédié alimenté par une file bornée `queue.Queue(maxsize=512)` (avec journalisation explicite si débordement) et regroupe tous ses seuils provisoires dans une dataclass configurable `DSPConfig`. Les filtres numériques sont implémentés en NumPy pur (biquads Butterworth d'ordre 2 par transformée bilinéaire recalculée selon la fréquence réelle mesurée $f_s$).

1.  **Contrôle qualité (`SignalQualityMonitor`)** :
    *   Fenêtre glissante de 4 s : calcule $f_s$ effectif et le taux de perte de paquets (à partir des trous de `(boot_id, seq)` après déduplication en mode ESP32, ou des écarts $\Delta t > 2{,}5 / f_s$ en mode BLE direct / CSV).
    *   Si $f_s < f_{s,\min}$ (défaut `35 Hz`) ou perte $> 3\,\%$, passe en `SignalState.DEGRADED` et gèle les alertes d'asymétrie.
2.  **Calibration 3D, convention d'axes et glissement de sangle (`MountingCalibrator`)** :
    *   *Convention physique de montage* : capteur fixé au sternum sur la sangle avec repère/port USB-C vers le poitrail (`+X` vers l'avant, `+Y` vers la gauche, `+Z` vers le haut). Cette convention lève l'ambiguïté de signe de $180^\circ$ sans calcul.
    *   *Calibration à l'arrêt (3 s)* : rejette la fenêtre si $\text{std}(|a|) > 0{,}05\,g$ (cheval en mouvement), puis calcule la matrice de rotation $R_0$ alignant le vecteur gravité moyen sur $+Z$ et projetant l'axe capteur $+X$ dans le plan horizontal. Produit `AnatomicalSample(timestamp, ax, ay, az, gx, gy, gz)` (accélération linéaire en $g$ après soustraction de $1\,g$ sur $+Z$, gyroscopes en $^\circ/\text{s}$).
    *   *Surveillance et adaptation lente sur `STRAIGHT`* : compare la gravité moyenne sur les segments `STRAIGHT` à $R_0$. Si une dérive soutenue $> 7^\circ$ apparaît sur 3 segments consécutifs, lève `SignalState.GIRTH_SLIP` (ce qui force `valid_for_baseline = 0` et suspend les alertes d'asymétrie) tout en adaptant lentement la matrice de travail $R(t)$ (plafonnée à $15^\circ$) afin de préserver la détection d'allure et de pied de galop sans interrompre la séance.
3.  **Segmentation géométrique (`TrackSegmenter`)** :
    *   Filtre passe-bas Butterworth 2e ordre (`0,8 Hz`) sur $\omega_z$ anatomique.
    *   Hystérésis explicite : entrée en courbe si $|\omega_z| > 8^\circ/\text{s}$ (`LEFT_TURN` si $> +8$, `RIGHT_TURN` si $< -8$), retour en `STRAIGHT` si $|\omega_z| < 5^\circ/\text{s}$.
4.  **Détection d'allure (`GaitClassifier`)** :
    *   Fenêtre glissante de 2,5 s (pas 0,25 s) sur $a_z'$ filtré passe-bande (`0,5–12 Hz`), énergie RMS et autocorrélation normalisée $r(\tau)$ :
        *   `HALT` : RMS $< 0{,}08\,g$.
        *   `WALK` : fréquence fondamentale $f_0 \in [0{,}7 ; 1{,}2[\text{ Hz}$ et RMS $< 0{,}35\,g$.
        *   `TROT` vs `CANTER` (y compris sur la zone de recouvrement $1{,}6\text{–}1{,}9\text{ Hz}$) : ratio des pics d'autocorrélation $\rho_{1/2} = r(T/2) / \max(r(T), \varepsilon)$ : `TROT` si $f_0 \in [1{,}2 ; 1{,}9]\text{ Hz}$ et $\rho_{1/2} \ge 0{,}65$ ; `CANTER` si $f_0 \in [1{,}6 ; 2{,}4]\text{ Hz}$ et ($\rho_{1/2} < 0{,}55$ ou RMS $\omega_y > 45^\circ/\text{s}$) ; sinon `UNKNOWN`.
    *   Vote majoritaire sur 3 fenêtres (0,75 s) pour stabiliser les transitions.
5.  **Détection du pied de galop (`CanterLeadDetector`)** :
    *   Actif après 1,5 s continu de `CANTER`.
    *   Corrélation croisée normalisée entre $a_z'$ et $a_y'$ sur la plage de décalage $\tau \in [-T/4, +T/4]$ sur 2 à 3 foulées : signe du décalage au pic de corrélation → `LEFT` ($\tau_{\text{peak}} > 0$) ou `RIGHT` ($\tau_{\text{peak}} < 0$), score de confiance $= |\rho(\tau_{\text{peak}})| \in [0, 1]$.
    *   Drapeau `is_counter_canter = True` si le pied détecté s'oppose à `TrackContext` (`LEFT_TURN` + `RIGHT`, ou `RIGHT_TURN` + `LEFT`) avec confiance $\ge 0{,}75$.
6.  **Symétrie au trot, atténuation du trot enlevé et dérive historique (`SymmetryAnalyzer`)** :
    *   Évalué uniquement sur les segments `TROT` + `STRAIGHT` d'au moins 4 foulées consécutives.
    *   Sur chaque foulée, extrait les deux pics verticaux consécutifs $A_1, A_2$ de $a_z'$ (distance minimale $0{,}35\,T$) et calcule l'indice signé $SI = (A_1 - A_2) / \max(A_1, A_2, 10^{-3}) \in [-1, +1]$.
    *   *Atténuation du biais du trot enlevé* : sépare les segments par signe d'harmonique à $f_0$ (diagonal A vs diagonal B) ; lorsque les deux diagonaux sont observés dans la séance, la moyenne des deux atténue la composante systématique liée au cavalier (sous hypothèse d'un effort cavalier comparable sur les deux diagonaux). Si un seul diagonal est observé, positionne `diagonal_bias_unisolated = True` et bloque les alertes `ALERT`.
    *   *Comparaison historique* : récupère `BaselineStats(session_count, si_mean, si_std)` sur les 10 dernières séances valides du cheval (`valid_for_baseline = 1`, écart-type échantillon `ddof=1`).
        *   Si `session_count < 5` → `BaselineState.LEARNING` (`X/5`).
        *   Sinon : $z = |SI - \mu| / \max(\sigma, \sigma_{\min})$ avec $\sigma_{\min} = 0{,}03$ :
            *   `NORMAL` si $z < 1{,}5$
            *   `WARNING` si $1{,}5 \le z \le 2{,}0$
            *   `ALERT` si $z > 2{,}0$ sur $\ge 3$ segments valides consécutifs (sans `DEGRADED`, `GIRTH_SLIP` ni `diagonal_bias_unisolated`).

### 4. Stockage local multi-chevaux (`src/storage/horse_store.py`)

Stockage dans `~/.local/share/wt9011dcl-gnome/` (`XDG_DATA_HOME`), avec schéma SQLite simplifié à 2 tables (`PRAGMA foreign_keys = ON`, `PRAGMA user_version = 1`) :

*   `horses(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE, notes TEXT DEFAULT '', created_at REAL NOT NULL)`
*   `sessions(id INTEGER PRIMARY KEY AUTOINCREMENT, horse_id INTEGER NOT NULL REFERENCES horses(id) ON DELETE CASCADE, started_at REAL NOT NULL, ended_at REAL NOT NULL, source_type TEXT NOT NULL, csv_path TEXT NOT NULL, stride_count INTEGER NOT NULL DEFAULT 0, si_mean REAL, si_std REAL, slip_detected INTEGER NOT NULL DEFAULT 0, diagonal_balanced INTEGER NOT NULL DEFAULT 0, alert_triggered INTEGER NOT NULL DEFAULT 0, valid_for_baseline INTEGER NOT NULL DEFAULT 0)`
*   **Règle explicite `valid_for_baseline = 1`** : vrai si et seulement si `stride_count >= 12` (trot en ligne droite), `slip_detected == 0`, `diagonal_balanced == 1`, taux de temps `DEGRADED < 5 %`, et `alert_triggered == 0` (empêche la contamination progressive de la référence par des séances anormales).
*   **Fichiers bruts CSV** : enregistrés dans `sessions/<horse_id>/<YYYYMMDD_HHMMSS>.csv`.

### 5. Interface Utilisateur — Vue Coach (`src/ui/coach_view.py`)

*   Ajout d'un onglet `coach` (« Mode Coach ») dans `Adw.ViewStack` (et d'une entrée `app.goto_coach` dans le menu principal de `window.py`), tout en conservant l'onglet par défaut actuel (`dashboard`) au démarrage pour ne pas perturber les utilisateurs généraux du capteur.
*   Widgets GTK4/Libadwaita natifs rafraîchis à 5–10 Hz via `GLib.idle_add`, conçus pour une lecture à 2 m : police ≥ 28 pt sur les cartes principales, contraste WCAG AAA (≥ 7:1) :
    *   Barre supérieure : sélecteur de cheval (+ dialogue CRUD profils), sélecteur de source (`BLE direct`, `ESP32 UDP`, `Simulateur`, `Relecture CSV`), bouton « Calibrer (3 s) » et bouton « Démarrer / Arrêter séance ».
    *   Cartes principales : **Allure**, **Piste & Pied de galop** (bandeau visuel si `CONTRE-GALOP`), **Symétrie vs Historique** (jauge `NORMAL`/`WARNING`/`ALERT` ou `Apprentissage référence X/5`), et bandeau qualité signal (`Hz`, `% perte`, `Glissement sangle`, `Biais diagonal non isolé`).

## Risks & Mitigations

| Risque / Mode de défaillance | Impact | Mitigation |
| :--- | :--- | :--- |
| **Déconnexion BLE en cours de séance** (PC ou ESP32) | Perte du flux temps réel et trous dans le CSV | Reconnexion automatique sur l'ESP32 (`NimBLE` scan/reconnect en boucle) et signalement immédiat `SIGNAL_DEGRADED` dans `CoachView` ; gel des alertes d'asymétrie jusqu'au rétablissement. |
| **Redémarrage ESP32 (coupure batterie)** | Réinitialisation de `seq` et `esp_ts_us` à 0 | Champ `boot_id` aléatoire dans chaque en-tête UDP ; changement de `boot_id` réinitialise proprement le suivi de séquence et incrémente un compteur de reconnexion. |
| **Coexistence radio 2,4 GHz Wi-Fi + BLE sur ESP32** | Pertes de paquets ou déconnexions BLE à haut débit | Recommander l'ESP32-S3 double-cœur, flux natif 50 Hz `0x61`, unicast strict (pas de broadcast 1 Mbps) et redondance glissante $k=1\text{–}2$ trames par datagramme UDP. |
| **NetworkManager déconnecte le SoftAP sans Internet** | Rupture de liaison sur le PC Linux | Documenter la configuration profil Wi-Fi Linux (`ipv4.never-default yes` / désactivation du connectivity-check sur le SSID `WT9011-Relay`) dans `README.md`. |
| **Surface UDP sur le sous-réseau SoftAP** | Injection de faux paquets sur port `5555` | SoftAP protégé par WPA2 (mot de passe dédié, pas de routage Internet) et relais strictement unidirectionnel (aucun canal de commande écriture GATT exposé en v1). |
| **Saturation mémoire ou disque sur de longues saisons** | Lag DSP ou disque plein | File DSP bornée `queue.Queue(maxsize=512)` avec comptage des pertes ; 50 Hz CSV ≈ 15 Mo/heure (~1,5 Go pour 100 séances), l'interface affiche l'espace utilisé et permet la suppression d'anciennes séances. |
| **Contamination de la référence glissante (« grenouille ébouillantée »)** | Masquage d'une dérive lente sur plusieurs semaines | Exclure automatiquement toute séance `alert_triggered = 1` ou `slip_detected = 1` de la référence (`valid_for_baseline = 0`), et imposer un plancher $\sigma_{\min} = 0{,}03$. |

## Non-Functional Requirements

*   **Performance & latence** : latence transport + affichage `< 150 ms` entre réception d'une trame et rafraîchissement de `CoachView` (distincte de la latence algorithmique des fenêtres DSP de `0,75–2,0 s` lors des transitions) ; `0` trame IMU perdue par écrasement UI dans le moteur DSP et l'enregistreur CSV même lorsque l'onglet Courbes Cairo 60 FPS est actif.
*   **Sécurité & confidentialité** : SoftAP ESP32 protégé par mot de passe WPA2 configurable à la compilation (`secrets.h` / build flag) ; zéro trafic Internet, données 100 % locales dans `$XDG_DATA_HOME`.
*   **Rétrocompatibilité** : les 7 vues existantes (`dashboard`, `curves`, `orientation`, `compass`, `scanner`, `recording`, `help`), le mode `SensorSimulator` et le format de colonnes CSV de `src/recorder.py` restent fonctionnels et inchangés.

## Alternatives Considered

### Alternative A : Relais mobile Android (BLE → Wi-Fi)

*   **Pros** : Réutilise le smartphone du cavalier sans matériel supplémentaire.
*   **Cons** : Charge de développement et de maintenance d'une seconde plateforme logicielle (BLE Android, service premier plan, veille Doze) et dépendance au téléphone du cavalier.
*   **Reason for Rejection** : Rejected by author: maintenir une application mobile dédiée est hors périmètre face à un pont matériel ESP32-C3/S3 en SoftAP couplé au BLE direct PC.

### Alternative B : Dongle Bluetooth Class-1 seul sur le PC du coach

*   **Pros** : Supprime tout relais intermédiaire et son firmware.
*   **Cons** : Atténuation forte du signal 2,4 GHz par le corps du cheval (capteur sous le sternum) en carrière 20×60 m.
*   **Reason for Rejection** : Rejected by author: fiabilité insuffisante en grande carrière. Le BLE direct PC reste conservé comme mode courte portée.

### Alternative C : Transport WebSocket / TCP entre l'ESP32 et le PC

*   **Pros** : Livraison garantie par TCP sans déduplication applicative.
*   **Cons** : Blocage en tête de file et rafales retardées sur un Wi-Fi de carrière bruité.
*   **Reason for Rejection** : Rejected by author: des datagrammes UDP unicast numérotés avec redondance glissante ($k=1\text{–}2$) maintiennent une latence bornée (`< 150 ms`) tout en récupérant les micro-pertes et en mesurant le taux de perte.

### Alternative D : Sélecteur runtime de 3 profils capteur (`50Hz_0x61`, `100Hz_0x61`, `50Hz_0x61_Quat`) et canal retour UDP `5556` dès la v1

*   **Pros** : Permet de tester 100 Hz et les quaternions `0x59` sans reconfigurer le capteur en dehors de l'application.
*   **Cons** : Les écritures GATT sont fréquemment refusées (`INSUFFICIENT_AUTHORIZATION` observé dans `src/ble_manager.py`), les trames `0x59`/`0x71` créent des snapshots IMU dupliqués dans `WitMotionParser`, aucun étage DSP v1 n'exige les quaternions, et le port retour `5556` augmente la complexité et la surface d'exposition du firmware ESP32.
*   **Reason for Rejection** : Rejected by author (deferred to v2): simplifier la v1 sur le flux natif `0x61` avec relais ESP32 strictement unidirectionnel, tout en conservant cette évolution en mémoire pour une version ultérieure.

### Alternative E : Classification par Machine Learning (Random Forest / 1D-CNN) dès la v1

*   **Pros** : Potentiel de précision supérieur sur le pied de galop et les transitions courtes.
*   **Cons** : Nécessite un jeu de données équin labellisé multi-chevaux avant tout fonctionnement initial.
*   **Reason for Rejection** : Rejected by author: le DSP classique est explicable dès le jour 1 ; les CSV bruts archivés permettront l'entraînement futur d'un modèle ML sans recollecte.

### Alternative F : Stockage historique en fichiers JSON/CSV sans SQLite

*   **Pros** : Aucun schéma relationnel à maintenir.
*   **Cons** : Requêtes longitudinales par cheval lentes et exposées aux écritures partielles.
*   **Reason for Rejection** : Rejected by author: SQLite (`sqlite3` standard Python) garantit des transactions atomiques sur 2 tables simples (`horses`, `sessions`) tout en gardant les CSV bruts.

--------------------------------------------------------------------------------

## Additional Resources

*   Brief d'idéation initial : [`concepts_brief.md`](./archive/concepts_brief.md)
*   Documentation existante du dépôt : [`README.md`](../../README.md), [`DEVELOPER_GUIDE.md`](../../DEVELOPER_GUIDE.md)
*   Code source de référence : [`src/protocol.py`](../../src/protocol.py), [`src/ble_manager.py`](../../src/ble_manager.py), [`src/recorder.py`](../../src/recorder.py), [`src/ui/window.py`](../../src/ui/window.py)

## Future Improvements

*   **Sélecteur de profils d'acquisition (`50Hz_0x61`, `100Hz_0x61`, `50Hz_0x61_Quat`) et canal de configuration ESP32** : réintroduire la sélection par séance (décodage `0x59`, commandes registres `0x02`/`0x03`, canal retour UDP `5556` authentifié) si la validation terrain montre un gain mesurable à 100 Hz ou avec quaternions.
*   **Classifieur ML pour le pied de galop** : entraîner un modèle léger (Random Forest ou 1D-CNN) sur les fichiers CSV bruts accumulés pour descendre sous 5 % d'erreur sur le pied de galop et le contre-galop.
*   **Retour audio en oreillette Bluetooth** : synthèse vocale ou bips discrets pour annoncer transitions, contre-galop ou alerte d'asymétrie sans quitter le cheval des yeux.
*   **Extension multi-capteurs** : ajouter une colonne `sensor_id` via migration SQLite (`ALTER TABLE`) pour synchroniser 2 ou 3 WT9011DCL (têtière, garrot, croupe) et distinguer asymétrie antérieure et postérieure.

--------------------------------------------------------------------------------

## Detailed Implementation Plan

L'implémentation est découpée en **5 phases incrémentales**. Chaque phase laisse le dépôt compilable et testé avant de passer à la suivante. Dépendances runtime Python : uniquement `numpy` (déjà utilisé) + bibliothèque standard (`sqlite3`, `queue`, `socket`, `threading`) — aucune dépendance `scipy`. Outils dev (`pytest`, `pytest-cov`, `ruff`) déclarés dans `pyproject.toml`.

### Phase 1 : Acquisition sans écrasement UI & `DataRecorder` asynchrone

#### 1. `pyproject.toml` (Create)
*   **Type / Scope** : Configuration outillage qualité/tests (TOML).
*   **Proposed Changes** : Déclarer la configuration `pytest`, `coverage` et `ruff` (règles standards Python 3) pour rendre les commandes de vérification reproductibles.

#### 2. `src/telemetry_source.py` (Create)
*   **Type / Scope** : Interface d'acquisition (Python).
*   **Proposed Changes** : Définir la classe abstraite `TelemetrySource` exposant `start()`, `stop()`, `register_lossless_callback(cb: Callable[[SensorData], None])`, `unregister_lossless_callback(cb)`, et `register_status_callback(cb: Callable[[str, str], None])`.

#### 3. `src/protocol.py` (Modify)
*   **Type / Scope** : Parseur binaire WitMotion (Python).
*   **Proposed Changes** :
    *   Ajouter sur `SensorData` les champs optionnels `seq_num: Optional[int] = None`, `source_ts: Optional[float] = None`, `boot_id: Optional[int] = None`, `is_imu_frame: bool = True` (sans modifier `to_dict()` ni les colonnes CSV).
    *   Dans `WitMotionParser.feed()`, marquer `is_imu_frame = True` uniquement pour les trames `0x61`, `0x51`, `0x52` et `is_imu_frame = False` pour les réponses de registres `0x71` (mag/batterie) et autres trames auxiliaires ; réinitialiser `seq_num`, `source_ts`, `boot_id` après chaque copie de snapshot.

#### 4. `src/ble_manager.py` (Modify)
*   **Type / Scope** : Source BLE direct PC (Python / Bleak).
*   **Proposed Changes** :
    *   Faire hériter `BLEManager` de `TelemetrySource`.
    *   Maintenir une liste `self._lossless_callbacks` invoquée synchronement dans `_on_parsed_data` (thread asyncio BLE) **avant** la mise à jour `latest_sensor_data` / `GLib.idle_add`, de sorte que chaque trame décodée par `self.parser` atteigne le DSP et l'enregistreur sans écrasement lié à la décimation UI.

#### 5. `src/recorder.py` (Modify)
*   **Type / Scope** : Enregistreur CSV asynchrone (Python).
*   **Proposed Changes** :
    *   Découpler l'ingestion de l'écriture disque via une `queue.Queue` interne et un thread d'écriture dédié : `add_sample(data)` effectue un `put_nowait` non bloquant (O(1)) sur les trames `is_imu_frame == True` ; le thread d'écriture draine par lots (flush toutes les 50 lignes et vidage complet garanti lors de `stop_recording()`).

#### 6. `src/esp32_udp_source.py` (Create)
*   **Type / Scope** : Source réseau UDP unidirectionnelle ESP32 (Python / `socket` + `threading`).
*   **Proposed Changes** :
    *   Implémenter `ESP32UDPSource(TelemetrySource)` : thread d'écoute UDP sur `0.0.0.0:5555` + thread heartbeat envoyant `b"WTHB"` vers `192.168.4.1:5555` toutes les 2 s.
    *   Décoder l'en-tête 20 octets (`struct.unpack('<2sHIQbBB', ...)`), valider `magic == b"WT"` et la taille du payload, dédupliquer les `frame_count` trames `0x61` par `(boot_id, seq)`, passer chaque nouvelle trame à un `WitMotionParser` interne, renseigner `seq_num`, `boot_id`, `source_ts = esp_ts_us / 1e6`, `rssi`, et dispatcher vers les callbacks sans perte + un callback UI décimé via `GLib.idle_add`.

#### 7. `tests/test_acquisition.py` (Create)
*   **Type / Scope** : Tests unitaires Phase 1 (`pytest`).
*   **Proposed Changes** : Tester `is_imu_frame` sur `0x61` vs `0x71`, la non-fuite de `seq_num`/`source_ts` entre snapshots, la livraison sans écrasement de `BLEManager` quand `pending_ui_idle=True`, la concurrence `DataRecorder` (`add_sample` worker + `stop_recording` UI), et `ESP32UDPSource` (décodage header, déduplication redondance $k=2$, détection perte `Δseq > 1`, changement de `boot_id`, paquets malformés).
*   **Checkpoint Phase 1** : `pytest tests/test_acquisition.py -v && ruff check src/ tests/`

---

### Phase 2 : Moteur DSP équin (`src/equine/`) et tests synthétiques

#### 8. `src/equine/__init__.py` et `src/equine/models.py` (Create)
*   **Type / Scope** : Modèles et configuration DSP (Python).
*   **Proposed Changes** :
    *   Définir `AnatomicalSample(timestamp, ax, ay, az, gx, gy, gz)`, `DSPConfig` (tous les seuils configurables avec valeurs par défaut documentées en §3), `BaselineStats(session_count, si_mean, si_std)`.
    *   Définir les énumérations `Gait` (`HALT`, `WALK`, `TROT`, `CANTER`, `UNKNOWN`), `TrackContext` (`STRAIGHT`, `LEFT_TURN`, `RIGHT_TURN`), `CanterLead` (`LEFT`, `RIGHT`, `UNKNOWN`), `SignalState` (`OK`, `DEGRADED`, `GIRTH_SLIP`), `BaselineState` (`LEARNING`, `NORMAL`, `WARNING`, `ALERT`), et la dataclass immuable `LocomotionSnapshot`.

#### 9. `src/equine/dsp.py` (Create)
*   **Type / Scope** : Composants DSP en NumPy pur (Python / NumPy).
*   **Proposed Changes** :
    *   Implémenter les filtres biquad Butterworth d'ordre 2 (transformée bilinéaire recalculée depuis $f_s$ mesuré).
    *   Implémenter les 6 classes cohésives décrites en §3 : `SignalQualityMonitor`, `MountingCalibrator` (calibration 3 s avec rejet de mouvement, repère `+X` avant, détection glissement `> 7°` + adaptation lente bornée à `15°`), `TrackSegmenter` (hystérésis `8°/s` / `5°/s`), `GaitClassifier` (autocorrélation + séparation recouvrement trot/galop), `CanterLeadDetector` (corrélation croisée $a_z'$ / $a_y'$ + `is_counter_canter`), et `SymmetryAnalyzer` (indice signé `SI`, séparation diagonaux trot enlevé + drapeau `diagonal_bias_unisolated`, z-score avec plancher $\sigma_{\min} = 0{,}03$ et états `LEARNING`/`NORMAL`/`WARNING`/`ALERT`).

#### 10. `src/equine/engine.py` (Create)
*   **Type / Scope** : Orchestrateur DSP threadé (Python / `queue.Queue` + `threading`).
*   **Proposed Changes** :
    *   Implémenter `EquineLocomotionEngine` consommant les `SensorData` (`is_imu_frame == True`) via `queue.Queue(maxsize=512)` dans un thread dédié, exécutant `SignalQualityMonitor` → `SymmetryAnalyzer`, agrégeant le résumé de séance (`stride_count`, `si_mean`, `si_std`, `slip_detected`, `diagonal_balanced`, `alert_triggered`, `valid_for_baseline`), et émettant `LocomotionSnapshot` décimé à 5–10 Hz.

#### 11. `tests/test_equine_dsp.py` (Create)
*   **Type / Scope** : Tests unitaires DSP (`pytest`).
*   **Proposed Changes** : Tester sur signaux synthétiques calibrés : arrêt, pas, trot symétrique, trot asymétrique, trot enlevé sur 1 vs 2 diagonaux (`diagonal_bias_unisolated`), galop pied gauche/droit, contre-galop, virages gauche/droite (hystérésis), glissement de sangle `> 7°`, `SignalQualityMonitor` (`seq_num` vs `Δt`), et cas limites `SymmetryAnalyzer` (`si_std == 0`, `< 4` foulées, `< 3` segments consécutifs, `WARNING` vs `ALERT`).
*   **Checkpoint Phase 2** : `pytest tests/test_equine_dsp.py -v && ruff check src/ tests/`

---

### Phase 3 : Persistance SQLite (`HorseStore`), Relecture CSV & Test d'intégration 5+1 séances

#### 12. `src/storage/__init__.py` et `src/storage/horse_store.py` (Create)
*   **Type / Scope** : Magasin SQLite local multi-chevaux (Python / `sqlite3`).
*   **Proposed Changes** :
    *   Créer et migrer (`PRAGMA user_version = 1`, `PRAGMA foreign_keys = ON`) `~/.local/share/wt9011dcl-gnome/equine.db` avec les tables `horses` et `sessions` (DDL §4).
    *   Exposer `list_horses`, `create_horse`, `update_horse`, `delete_horse`, `save_session`, `list_sessions(horse_id)` et `get_horse_baseline(horse_id, window=10) -> BaselineStats` (moyenne et écart-type échantillon `ddof=1` des 10 dernières séances `valid_for_baseline = 1`).

#### 13. `src/csv_replay_source.py` (Create)
*   **Type / Scope** : Source de relecture CSV hors-ligne (Python).
*   **Proposed Changes** :
    *   Implémenter `CSVReplaySource(TelemetrySource)` lisant les fichiers CSV `DataRecorder` (`Timestamp_Epoch`, `Accel_*`, `Gyro_*`, `Roll/Pitch/Yaw`, `Quat_*`) et émettant `SensorData(is_imu_frame=True)` à vitesse `1×` ou `max` (analyse rapide).

#### 14. `tests/test_horse_store.py` et `tests/test_equine_integration.py` (Create)
*   **Type / Scope** : Tests unitaires stockage et test d'intégration E2E (`pytest`).
*   **Proposed Changes** :
    *   `test_horse_store.py` : CRUD, suppression en cascade, isolation multi-chevaux, exclusion des séances `valid_for_baseline = 0`, calcul de référence glissante à 5 et 10 séances.
    *   `test_equine_integration.py` : relecture complète de 5 séances CSV symétriques + 1 séance asymétrique via `CSVReplaySource` → `EquineLocomotionEngine` → `HorseStore`, vérifiant `0` trame perdue, transition `LEARNING (5/5)` → `ALERT`, et non-contamination de la référence par la 6e séance en alerte.
*   **Checkpoint Phase 3** : `pytest tests/ --cov=src --cov-report=term-missing && ruff check src/ tests/`

---

### Phase 4 : Interface GTK4 Mode Coach & intégration `MainWindow`

#### 15. `src/ui/coach_view.py` (Create)
*   **Type / Scope** : Vue Coach GTK4/Libadwaita (Python).
*   **Proposed Changes** :
    *   Implémenter `CoachView(Gtk.Box)` prenant `(horse_store, engine, on_source_changed, on_session_toggle, on_calibrate)` : sélecteur de cheval (+ dialogue CRUD profils), sélecteur de source (`BLE direct`, `ESP32 UDP`, `Simulateur`, `Relecture CSV`), boutons Calibration (3 s) et Séance (Démarrer/Arrêter).
    *   Afficher les cartes Allure, Piste + Pied de galop (bandeau `CONTRE-GALOP`), Symétrie vs Historique (`NORMAL`/`WARNING`/`ALERT` ou `Apprentissage référence X/5`) et état qualité signal (`Hz`, `% perte`, `Glissement sangle`, `Biais diagonal non isolé`).

#### 16. `src/ui/window.py` (Modify)
*   **Type / Scope** : Fenêtre principale Libadwaita (Python).
*   **Proposed Changes** :
    *   Instancier `HorseStore`, `ESP32UDPSource`, `CSVReplaySource`, `EquineLocomotionEngine` et `CoachView`.
    *   Retirer `self.recorder.add_sample(data)` de `_on_sensor_data` et brancher `DataRecorder.add_sample` + `EquineLocomotionEngine.enqueue` sur le callback sans perte de la source active (y compris `SensorSimulator` pour préserver l'enregistrement en mode simulation hors-ligne) ; relayer également les `SensorData` décimés de `ESP32UDPSource` et `CSVReplaySource` vers `_on_sensor_data` pour alimenter les 7 vues techniques.
    *   Ajouter `CoachView` dans `self.view_stack` (`"coach"`, `"Mode Coach"`) et l'entrée `app.goto_coach` dans `nav_section` du menu principal, en conservant `"dashboard"` comme onglet initial au démarrage.
    *   Dans `_on_close_request`, signaler l'arrêt, fermer la source active, joindre le thread `EquineLocomotionEngine` et flusher/fermer `DataRecorder`.

#### 17. `main.py` et `style.css` (Modify)
*   **Type / Scope** : Point d'entrée et styles GTK4 (Python / CSS).
*   **Proposed Changes** :
    *   `main.py` : enregistrer l'action `app.goto_coach` dans `_setup_actions`.
    *   `style.css` : ajouter les classes contrastées (WCAG AAA ≥ 7:1, police ≥ 28 pt) pour la vue Coach (`.coach-gait-label`, `.coach-badge-ok`, `.coach-badge-warn`, `.coach-badge-alert`, `.coach-counter-canter-banner`).
*   **Checkpoint Phase 4** : `python3 -m compileall main.py src tests && pytest tests/ -v && ruff check src/ tests/ main.py`

---

### Phase 5 : Firmware pont ESP32-C3/S3 & Documentation

#### 18. `firmware/esp32_relay/platformio.ini` et `firmware/esp32_relay/src/main.cpp` (Create)
*   **Type / Scope** : Firmware pont matériel unidirectionnel (C++ / PlatformIO / `h2zero/NimBLE-Arduino`).
*   **Proposed Changes** :
    *   `platformio.ini` : cibler `esp32-s3-devkitc-1` (recommandé) et `esp32-c3-devkitm-1` avec `h2zero/NimBLE-Arduino` et build flags pour `WIFI_SSID` / `WIFI_PASS` (ou inclusion optionnelle de `secrets.h` ignoré par Git).
    *   `src/main.cpp` : démarrer SoftAP WPA2 (`192.168.4.1`), scanner/connecter en boucle le périphérique BLE dont le nom contient `WT901` ou `WIT` et s'abonner aux `NOTIFY_UUIDS` (`ffe1`/`ffe4`/`fff1`/`ffe9`), écouter les heartbeats `b"WTHB"` sur UDP `5555` pour mémoriser l'IP/port unicast du PC (timeout 10 s), et envoyer chaque notification `0x61` dans l'enveloppe 20 octets (`'<2sHIQbBB'`) avec `boot_id` aléatoire et redondance glissante des $k=1\text{–}2$ trames précédentes.

#### 19. `README.md` et `DEVELOPER_GUIDE.md` (Modify)
*   **Type / Scope** : Documentation projet (Markdown).
*   **Proposed Changes** :
    *   `README.md` : corriger la mention obsolète Matplotlib (Cairo GTK4), documenter le Mode Coach, la fixation sternum (`+X` vers l'avant), le choix de source (BLE direct vs ESP32 SoftAP vs CSV) et le réglage NetworkManager pour SoftAP sans Internet.
    *   `DEVELOPER_GUIDE.md` : documenter `TelemetrySource`, l'enveloppe UDP `5555` avec redondance glissante, le pipeline DSP `src/equine/` (`DSPConfig`), le schéma SQLite 2 tables et le firmware `firmware/esp32_relay/`.
*   **Checkpoint Phase 5** : `cd firmware/esp32_relay && pio run`

### Verification Plan

*   **Compilation/Build** :
    *   Python : `python3 -m compileall main.py src tests`
    *   Firmware ESP32 : `cd firmware/esp32_relay && pio run` (cibles `esp32-s3-devkitc-1` et `esp32-c3-devkitm-1`).
*   **Unit Tests** : `pytest tests/ -v` (Phases 1 à 3 : acquisition, DSP synthétique, stockage SQLite, relecture CSV).
*   **Static Analysis & Linting** : `ruff check src/ tests/ main.py` (code de retour `0`, zéro erreur).
*   **Test Coverage Requirement** : `pytest --cov=src --cov-report=term-missing` avec couverture minimale de **80 %** sur `src/equine/`, `src/storage/`, `src/esp32_udp_source.py`, `src/csv_replay_source.py` et les ajouts dans `src/protocol.py` / `src/recorder.py`.
*   **E2E / Integration & Validation Terrain** :
    *   Intégration automatisée (`tests/test_equine_integration.py`) : relecture 5+1 séances CSV vérifiant 0 trame perdue, transition `LEARNING` → `ALERT` et non-contamination de la référence.
    *   Test matériel en boucle : WT9011DCL → ESP32 SoftAP → `ESP32UDPSource` à 50 Hz sur 10 minutes vérifiant perte post-déduplication `< 1 %` et latence transport+UI `< 150 ms`.
    *   Validation terrain (Question ouverte 1) : mesure du taux de désaccord par fenêtre de 1 s en régime établi (hors transitions de 2 s) contre vidéo synchronisée annotée par le coach — cibles `< 5 %` (allure, sens de piste) et `< 10 %` (pied de galop).

--------------------------------------------------------------------------------

*Drafted & Revised with EGM*
