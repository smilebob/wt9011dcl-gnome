# Suivi Temps Réel de la Locomotion Équine dans `wt9011dcl-gnome`

*   **Author:** smilebob
*   **Status:** Draft
*   **Date:** 2026-12-22

--------------------------------------------------------------------------------

## Overview

Ce document décrit l'extension de l'application Linux/GNOME `wt9011dcl-gnome` pour le suivi en temps réel de la locomotion équine par un coach au bord de la carrière. À partir d'un seul capteur inertiel 9-axes WitMotion WT9011DCL-BT5.0 fixé à la sangle (au niveau du sternum du cheval), le système identifie l'allure (arrêt, pas, trot, galop), la main courante (sens sur la piste et pied de galop) et signale les dérives d'asymétrie par rapport à l'historique propre à chaque cheval. L'acquisition fonctionne indifféremment en **BLE direct avec le PC** (proximité / longe) ou via un **relais matériel ESP32-C3/S3** (pont BLE → Wi-Fi UDP en mode point d'accès) pour couvrir une carrière complète de 20×60 m.

## The Problem

Aujourd'hui, `wt9011dcl-gnome` affiche des courbes brutes d'accélération, de gyroscope et d'orientation destinées au débogage capteur, avec trois limites qui empêchent son usage en coaching équestre :

1. **Aucune interprétation locomotrice** : le coach ne peut pas déduire à l'œil nu, sur des courbes brutes, le pied de galop, les transitions d'allure ou une dérive lente d'asymétrie entre deux séances espacées de plusieurs semaines.
2. **Contrainte physique de la portée BLE et pertes de trames** : le BLE direct entre la sangle du cheval et le PC du coach ne couvre pas une carrière complète, et le gestionnaire BLE actuel (`src/ble_manager.py`) écrase volontairement les trames intermédiaires lorsque la boucle GTK est chargée, ce qui casse tout calcul de symétrie de foulée.
3. **Absence de mémoire par cheval et de contexte géométrique** : sans profils multi-chevaux ni séparation entre lignes droites et courbes (où un cheval sain s'incline naturellement vers l'intérieur), les mesures ne sont pas comparables d'une séance à l'autre. De plus, le trot enlevé du cavalier et le glissement progressif de la sangle introduisent des biais qui ressemblent à un déséquilibre du cheval.

La solution proposée découple la source de télémétrie (BLE direct, relais ESP32 UDP, relecture CSV) autour d'un tampon sans perte, ajoute un moteur de traitement du signal équin calibré à l'arrêt, stocke un historique local par cheval (référence construite sur 5 séances) et expose une vue « Coach » lisible en un coup d'œil en bord de piste.

## Goals

*   **Acquisition interchangeable sans perte** : supporter (1) BLE direct PC, (2) flux UDP horodaté/numéroté depuis un pont ESP32-C3/S3 en mode SoftAP, et (3) relecture de fichiers CSV existants, tous connectés à un tampon DSP et d'enregistrement sans perte avant décimation UI.
*   **Gestion multi-chevaux et historique local** : créer et sélectionner des profils par cheval, enregistrer chaque séance localement (métadonnées + données brutes) et construire automatiquement une référence d'asymétrie après **5 séances** valides.
*   **Calibration et contrôle qualité du signal** : calibrer l'orientation du capteur à l'arrêt, ré-estimer les axes en ligne droite pour détecter un glissement de sangle, et afficher en direct la fréquence réelle et le taux de perte de paquets.
*   **Segmentation géométrique** : distinguer automatiquement ligne droite, courbe à main gauche et courbe à main droite à partir du gyroscope en lacet.
*   **Indicateurs locomoteurs avec seuils vérifiables** :
    *   Allure (arrêt, pas, trot, galop) en régime établi : taux d'erreur `< 5 %` (hors fenêtres de transition de 1–2 s).
    *   Sens de piste en courbe (main gauche / main droite) : taux d'erreur `< 5 %`.
    *   Pied de galop (galop à gauche / galop à droite, indépendant du sens de piste pour détecter le contre-galop) : taux d'erreur `< 10 %` en v1, accompagné d'un indice de confiance.
    *   Dérive d'asymétrie du tronc vs historique du cheval : alerte statistique lorsque l'indice de symétrie au trot en ligne droite s'écarte de plus de 2σ de la référence glissante du cheval (avec filtrage du biais du trot enlevé lorsque les deux diagonaux sont observables, ou avertissement explicite si le biais ne peut pas être isolé).
*   **Ergonomie bord de piste** : fournir une vue « Coach » dédiée, très contrastée et lisible à distance, sans casser les vues techniques existantes (courbes, 3D, boussole, enregistrement).

## Non-Goals

*   **Application mobile Android** : écartée au profit du pont matériel ESP32-C3/S3 et du BLE direct PC.
*   **Diagnostic vétérinaire de boiterie** : l'outil ne diagnostique pas de pathologie et n'attribue pas une asymétrie aux antérieurs plutôt qu'aux postérieurs (limite physique d'un capteur unique au sternum).
*   **Fusion multi-capteurs** : la v1 n'utilise qu'un seul capteur WT9011DCL (le schéma de données reste néanmoins extensible par identifiant de capteur).
*   **Synchronisation cloud ou comptes utilisateurs** : tout reste stocké localement sur le PC Linux.
*   **Reconnaissance de figures de dressage ou de sauts d'obstacles** : les sauts et figures serrées sont exclus du calcul de symétrie.

## Open Questions

*   **Question 1 (Protocole de validation terrain)** : Quelle méthode de vérité terrain sera utilisée pour mesurer les seuils `< 5 %` (allure, sens de piste) et `< 10 %` (pied de galop) sur le terrain (ex. vidéo synchronisée annotée par le coach sur 3 à 5 chevaux) ?

## Critical User Journeys (CUJs)

### CUJ 1 : Démarrage d'une séance en carrière avec relais ESP32

*   **Given** : Le capteur WT9011DCL est fixé à la sangle (sternum) et allumé ; le pont ESP32-C3/S3 est allumé en mode SoftAP ; le PC du coach est connecté au Wi-Fi de l'ESP32 ; le cheval « Eclipse » dispose déjà de 5 séances de référence.
*   **When** : Le coach ouvre `wt9011dcl-gnome`, sélectionne le profil « Eclipse », choisit la source « Relais ESP32 (UDP) », maintient le cheval à l'arrêt 3 secondes pour la calibration, puis lance la séance.
*   **Then** : La vue Coach affiche l'indicateur de liaison (fréquence réelle en Hz, perte de paquets = 0 %), confirme la calibration, puis met à jour en direct l'allure, le sens de piste, le pied de galop (avec score de confiance) et la jauge de symétrie par rapport à la référence d'Eclipse, tout en enregistrant les trames brutes sans perte sur disque.

### CUJ 2 : Détection d'un contre-galop ou d'une dérive d'asymétrie

*   **Given** : Une séance est en cours sur un cheval disposant d'une référence établie (≥ 5 séances).
*   **When** : Le cheval part au galop à main gauche sur le pied droit (contre-galop), ou présente en ligne droite au trot une asymétrie de tronc supérieure de plus de 2σ à sa référence historique sur plusieurs foulées consécutives.
*   **Then** : La vue Coach distingue explicitement « Piste : Gauche » et « Galop : Pied Droit » (signalant le contre-galop), ou fait passer la jauge d'asymétrie en état d'alerte (avec indication de confiance et mention si un glissement de sangle ou un biais de diagonal unique est suspecté).

### CUJ 3 : Travail à proximité en BLE direct ou relecture post-séance

*   **Given** : Le coach travaille un jeune cheval en longe (sans ESP32) ou souhaite revoir une séance enregistrée la veille.
*   **When** : Il sélectionne soit la source « BLE direct PC », soit « Relecture CSV » sur un fichier de séance existant, et choisit le profil du cheval.
*   **Then** : Le même pipeline d'analyse locomotrice s'exécute sans modification de configuration ; pour un cheval ayant moins de 5 séances, l'interface affiche « Apprentissage référence (X/5) » et enregistre la séance pour enrichir progressivement sa référence.

## Technical Plan (Architecture)

### 1. Vue d'ensemble et flux de données

L'architecture sépare strictement trois couches : **acquisition sans perte**, **moteur DSP équin + stockage**, et **affichage GTK4 décimé**. Le défaut critique du code actuel (`src/ble_manager.py` qui écrase les trames avant `GLib.idle_add`) est corrigé en branchant l'enregistrement et le DSP sur un flux brut thread-safe *avant* toute décimation UI.

```text
[WT9011DCL-BT5.0 (Sternum)]
      |                     \
      | (BLE direct)         \ (BLE courte portée)
      v                       v
[DirectBLESource]      [ESP32-C3/S3 SoftAP] --(Wi-Fi UDP numéroté)--> [ESP32UDPSource]
      \                       |                                             /
       \              [CSVReplaySource]                                    /
        \                     |                                           /
         +--------------------+------------------------------------------+
                              v
                 [TelemetrySource Interface]
                              | (octets bruts + seq + ts_source)
                              v
                 [WitMotionParser (0x61, 0x71, 0x51..0x59)]
                              | (chaque trame, SANS PERTE, thread acquisition)
             +----------------+----------------+
             |                                 |
             v                                 v
   [DataRecorder (CSV)]            [RingBuffer sans perte]
   (écriture thread-safe)                      |
                                               v
                                   [EquineLocomotionEngine] (thread DSP dédié)
                                    1. Contrôle qualité (Hz réel, % perte)
                                    2. Calibration 3D + détection glissement
                                    3. Segmentation Droite / Courbe G / Courbe D
                                    4. Allure (Pas / Trot / Galop)
                                    5. Pied de galop + Contre-galop
                                    6. Symétrie trot + filtre diagonal + Z-score SQLite
                                               |
                              +----------------+----------------+
                              |                                 |
                              v                                 v
                    [HorseStore (SQLite)]          [Dispatcher UI décimé (5-10 Hz)]
                    (profils, séances,                          | (GLib.idle_add)
                     référence 5 séances)                       v
                                                   [CoachView + Vues existantes]
```

### 2. Couche d'acquisition (`TelemetrySource`) et profils capteur

*   **Interface `TelemetrySource`** (`src/telemetry_source.py`) : contrat commun (`start()`, `stop()`, `configure_sensor(profile)`, `register_frame_callback(cb)`, `register_status_callback(cb)`).
*   **Profils d'acquisition sélectionnables à chaque séance** :
    1. `50Hz_0x61` : trame combinée `0x61` à 50 Hz.
    2. `100Hz_0x61` : trame combinée `0x61` à 100 Hz.
    3. `50Hz_0x61_Quat` : trame `0x61` + quaternions (`0x59` ou registre `0x51`) à 50 Hz.
    *   En mode BLE direct (ou via commande transmise au relais ESP32), la séquence de registres WitMotion (`0x03` pour la fréquence, `0x02` pour le contenu de trame) est envoyée au démarrage. Si l'écriture GATT échoue (`INSUFFICIENT_AUTHORIZATION`), le système reste en lecture seule, mesure la fréquence réelle $f_s$ et adapte dynamiquement ses filtres.
*   **Correction dans `src/protocol.py`** : `_parse_11byte_packet` ne décode actuellement pas `0x59` (quaternions 11 octets) alors que le flag `0x59` est listé ligne 157. Le décodage `0x59` (`q0..q3 / 32768.0`) sera ajouté et `SensorData` recevra un champ optionnel `seq_num` et `source_ts`.
*   **Protocole UDP du relais ESP32 (`src/esp32_udp_source.py` + `firmware/esp32_relay/`)** :
    *   L'ESP32-C3/S3 crée son propre point d'accès Wi-Fi WPA2 (`SoftAP`, IP fixe `192.168.4.1`) et agit comme client BLE (`NimBLE`) vers le WT9011DCL.
    *   Chaque notification BLE reçue est encapsulée dans un datagramme UDP binaire envoyé sur le port `5555` vers le PC du coach (unicast après paquet de découverte/heartbeat, ou broadcast sous-réseau `192.168.4.255`) :
        *   `magic` (2 octets : `0x57 0x54`)
        *   `seq` (`uint32` little-endian) — permet de compter exactement les paquets perdus (`Δseq - 1`)
        *   `esp_ts_us` (`uint64` little-endian) — horodatage microseconde monotone de l'ESP32
        *   `rssi` (`int8`) — niveau signal BLE capteur↔ESP32
        *   `payload_len` (`uint8`) + `payload` (octets bruts WitMotion, ex. 20 octets pour `0x61`).
    *   Aucun traitement biomécanique ne tourne sur l'ESP32.

### 3. Moteur de traitement du signal équin (`src/equine/`)

Le moteur s'exécute dans un thread dédié alimenté par une file/tampon sans perte, et adapte tous ses coefficients de filtre à la fréquence réelle mesurée $f_s$ :

1.  **Contrôle qualité du signal (`quality.py`)** :
    *   Calcule sur une fenêtre glissante de 4 s : fréquence effective $f_s$, taux de perte de paquets (via `seq`), et stabilité d'horodatage.
    *   Si $f_s < 35\text{ Hz}$ ou perte $> 3\,\%$, passe en état `SIGNAL_DEGRADED` et gèle le calcul d'asymétrie (pour éviter les faux positifs).
2.  **Calibration 3D et détection de glissement de sangle (`calibration.py`)** :
    *   *Calibration à l'arrêt (3 s)* : calcule la matrice de rotation $R_0$ qui aligne le vecteur gravité moyen mesuré sur l'axe vertical anatomique $+Z$ (ou le quaternion de référence si le profil `50Hz_0x61_Quat` fournit des quaternions valides).
    *   *Auto-alignement et surveillance en ligne droite* : sur les segments identifiés comme `DROITE`, estime l'axe longitudinal $+X$ par composante principale (ACP) du plan horizontal et surveille l'écart angulaire entre la gravité moyenne courante et $R_0$. Si une dérive soutenue $> 7^\circ$ apparaît sur plusieurs lignes droites, émet l'état `GIRTH_SLIP` (avertissement « Glissement de sangle ») et suspend les alertes d'asymétrie jusqu'à recalibration.
3.  **Segmentation géométrique (`segmentation.py`)** :
    *   Filtre passe-bas (coupure 0,8 Hz) sur la vitesse de lacet anatomique $\omega_z$.
    *   Classification avec hystérésis : `DROITE` ($|\omega_z| < 8^\circ/\text{s}$), `COURBE_GAUCHE` ($\omega_z > +8^\circ/\text{s}$), `COURBE_DROITE` ($\omega_z < -8^\circ/\text{s}$).
4.  **Détection d'allure (`gait.py`)** :
    *   Fenêtre glissante de 2,5 s (recouvrement 0,25 s) sur l'accélération verticale linéaire $a_z'$ (filtrée passe-bande 0,5–12 Hz).
    *   Utilise l'énergie RMS et l'autocorrélation normalisée :
        *   `ARRET` : RMS $< 0,08\,g$.
        *   `PAS` : fréquence dominante 0,7–1,2 Hz, faible énergie verticale.
        *   `TROT` : fréquence de foulée 1,2–1,9 Hz, deux pics symétriques par foulée (fort pic d'autocorrélation à $T/2$ et $T$).
        *   `GALOP` : fréquence de foulée 1,6–2,4 Hz, forte asymétrie entre $T/2$ et $T$ dans l'autocorrélation et forte amplitude de tangage $\omega_y$.
    *   Un vote majoritaire court (hystérésis ~0,5 s) stabilise l'affichage tout en respectant la fenêtre de transition de 1–2 s.
5.  **Détection du pied de galop (`canter_lead.py`)** :
    *   Actif uniquement lorsque `gait == GALOP` depuis au moins 1,5 s.
    *   Analyse le déphasage (corrélation croisée) entre l'accélération verticale $a_z'$, l'accélération latérale $a_y'$ et le roulis/tangage sur 2 à 3 foulées consécutives pour déterminer `PIED_GAUCHE` ou `PIED_DROIT` avec un score de confiance `[0..1]`.
    *   Compare le pied détecté au sens de piste (`COURBE_GAUCHE` / `COURBE_DROITE`) : en cas d'opposition avec confiance $\ge 0,75$, lève le drapeau `CONTRE_GALOP`.
6.  **Symétrie au trot, filtre du trot enlevé et dérive historique (`symmetry.py`)** :
    *   Évalué uniquement sur les segments `TROT` + `DROITE` d'au moins 4 foulées consécutives (hors transitions et courbes).
    *   Pour chaque foulée, compare les deux demi-foulées (diagonaux A et B) sur l'amplitude verticale $a_z'$ et latérale $a_y'$ afin de produire un indice de symétrie signé $SI \in [-1, +1]$.
    *   *Filtrage du biais du trot enlevé* : sépare les segments selon le sens de piste précédent ou le changement de signe d'harmonique (diagonal A vs diagonal B). Lorsque les deux diagonaux sont observés dans la séance, la moyenne des deux annule la composante constante liée au cavalier et isole l'asymétrie propre au cheval. Si un seul diagonal a été observé, le moteur conserve l'indice brut mais positionne le drapeau `DIAGONAL_BIAS_UNISOLATED` (affiché dans la vue Coach) et n'émet pas d'alerte d'asymétrie.
    *   *Comparaison historique* : tant que le cheval compte `< 5` séances valides en base, l'état est `LEARNING_BASELINE (X/5)`. À partir de 5 séances valides, calcule le z-score par rapport à la moyenne et l'écart-type glissants des 10 dernières séances valides. Si $|z| > 2,0$ sur au moins 3 segments valides consécutifs (sans `GIRTH_SLIP` ni `DIAGONAL_BIAS_UNISOLATED`), déclenche l'alerte `ASYMMETRY_DRIFT`.

### 4. Stockage local multi-chevaux (`src/storage/horse_store.py`)

Stockage local dans `~/.local/share/wt9011dcl-gnome/` (`XDG_DATA_HOME`) :
*   **Base SQLite `equine.db`** :
    *   `horses(id, name, notes, created_at)`
    *   `sessions(id, horse_id, started_at, ended_at, source_type, sensor_profile, csv_path, valid_for_baseline, summary_json)`
    *   `session_metrics(id, session_id, gait, context, stride_count, si_mean, si_std, slip_detected, diagonal_balanced)`
*   **Fichiers bruts CSV** : enregistrés dans `sessions/<horse_id>/<YYYYMMDD_HHMMSS>.csv` via `DataRecorder` (thread-safe, sans perte), permettant la relecture complète et le ré-entraînement futur d'algorithmes.

### 5. Interface Utilisateur — Vue Coach (`src/ui/coach_view.py`)

*   Ajout d'un onglet `coach` (« Mode Coach ») en première position de `Adw.ViewStack` dans `src/ui/window.py`, en conservant intactes les 7 vues techniques existantes.
*   Zéro rendu Matplotlib dans la vue Coach : widgets GTK4/Libadwaita natifs à fort contraste rafraîchis à 5–10 Hz via `GLib.idle_add` :
    *   Barre supérieure : sélecteur de cheval (+ bouton gestion des profils), sélecteur de source (`BLE direct`, `ESP32 UDP`, `Relecture CSV`), sélecteur de profil capteur (`50Hz_0x61`, `100Hz_0x61`, `50Hz_0x61_Quat`), bouton « Calibrer (3 s) » et bouton « Démarrer / Arrêter séance ».
    *   Cartes principales lisibles à distance : **Allure**, **Piste & Pied de galop** (bandeau visuel dédié si `CONTRE_GALOP`), **Symétrie vs Historique** (jauge vert/orange/rouge ou état `Référence X/5`), et bandeau d'état signal (`Hz`, `% perte`, `Glissement sangle`, `Biais diagonal`).

## Non-Functional Requirements

*   **Performance & latence** : latence bout-en-bout `< 150 ms` sur la vue Coach (capteur → ESP32 → UDP → DSP → GTK) ; `0` trame perdue dans le tampon DSP et l'enregistreur CSV à 100 Hz même lorsque l'onglet Courbes Matplotlib est actif.
*   **Sécurité & confidentialité** : SoftAP ESP32 protégé par mot de passe WPA2 configurable ; aucune donnée transmise sur Internet, stockage exclusivement local dans `$XDG_DATA_HOME`.
*   **Rétrocompatibilité** : les 7 vues existantes (`dashboard`, `curves`, `orientation`, `compass`, `scanner`, `recording`, `help`) et le format de colonnes CSV actuel de `src/recorder.py` restent inchangés (seules des métadonnées optionnelles en SQLite sont ajoutées).

## Alternatives Considered

### Alternative A : Relais mobile Android (BLE → Wi-Fi)

*   **Pros** : Réutilise un smartphone déjà possédé par le cavalier, sans achat ni flashage d'un microcontrôleur dédié.
*   **Cons** : Impose le développement et la maintenance d'un second produit logiciel (pile BLE Android, service au premier plan, survie au mode Doze, gestion batterie/permissions) et crée une dépendance opérationnelle au téléphone du cavalier.
*   **Reason for Rejection** : Rejected by author: coût de maintenance mobile disproportionné face à un pont matériel ESP32-C3/S3 en SoftAP dédié, complété par le mode BLE direct PC pour les usages à courte portée.

### Alternative B : Dongle Bluetooth Class-1 seul sur le PC du coach

*   **Pros** : Supprime totalement le relais intermédiaire, son alimentation et son firmware.
*   **Cons** : Le capteur étant fixé sous le sternum, le corps du cheval atténue fortement le signal BLE 2,4 GHz ; la liaison reste instable sur une carrière de 20×60 m ou dans un manège à charpente métallique.
*   **Reason for Rejection** : Rejected by author: fiabilité insuffisante en grande carrière. Le BLE direct PC est conservé comme source interchangeable pour le travail à proximité (longe, petit manège), mais ne remplace pas le relais ESP32.

### Alternative C : Transport WebSocket / TCP entre l'ESP32 et le PC

*   **Pros** : Livraison ordonnée et garantie par TCP sans gestion manuelle de numéros de séquence.
*   **Cons** : Sur un lien Wi-Fi de carrière soumis aux coupures brèves, les retransmissions TCP provoquent un blocage en tête de file et des rafales retardées qui faussent la latence temps réel de la vue Coach.
*   **Reason for Rejection** : Rejected by author: des datagrammes UDP numérotés et horodatés maintiennent une latence bornée (< 150 ms) et permettent au contrôle qualité DSP de mesurer explicitement le taux de perte exact.

### Alternative D : Classification par Machine Learning (Random Forest / 1D-CNN) dès la v1

*   **Pros** : Potentiel de précision supérieur sur le pied de galop (notamment contre-galop) et les transitions courtes.
*   **Cons** : Exige un jeu de données équin labellisé multi-chevaux avant tout fonctionnement initial, et reste moins explicable pour un coach lorsqu'un faux positif survient.
*   **Reason for Rejection** : Rejected by author: le traitement du signal classique est explicable et utilisable immédiatement. Les fichiers CSV bruts étant archivés sans perte dès la première séance, un modèle ML pourra être entraîné en phase ultérieure sans refaire d'acquisitions.

### Alternative E : Stockage historique exclusivement en arborescence JSON/CSV

*   **Pros** : Aucun schéma relationnel à migrer.
*   **Cons** : Agrégations longitudinales (moyenne et écart-type des 5 à 10 dernières séances valides par cheval) plus lentes et exposées aux corruptions d'écriture partielle.
*   **Reason for Rejection** : Rejected by author: SQLite (`sqlite3` natif en Python) fournit des transactions atomiques et des requêtes simples par cheval, tout en conservant les fichiers CSV bruts compatibles avec `src/recorder.py`.

--------------------------------------------------------------------------------

### Additional Resources

*   RFC d'idéation initiale : [`docs/designs/equine-locomotion-monitoring.md`](./docs/designs/equine-locomotion-monitoring.md)
*   Documentation existante du dépôt : [`README.md`](./README.md), [`DEVELOPER_GUIDE.md`](./DEVELOPER_GUIDE.md)
*   Code source de référence : [`src/protocol.py`](./src/protocol.py), [`src/ble_manager.py`](./src/ble_manager.py), [`src/recorder.py`](./src/recorder.py), [`src/ui/window.py`](./src/ui/window.py)

### Future Improvements

*   **Classifieur ML pour le pied de galop** : Entraîner un modèle léger (Random Forest ou 1D-CNN) sur les fichiers CSV bruts accumulés pour descendre sous `< 5 %` d'erreur sur le pied de galop et le contre-galop.
*   **Retour audio en oreillette Bluetooth** : Synthèse vocale ou bips discrets pour annoncer au coach les transitions, le contre-galop ou une alerte d'asymétrie sans quitter le cheval des yeux.
*   **Extension multi-capteurs** : Exploiter l'identifiant capteur prévu dans le schéma pour synchroniser 2 ou 3 WT9011DCL (têtière, garrot, croupe) et distinguer asymétrie antérieure et postérieure.

--------------------------------------------------------------------------------

## Detailed Implementation Plan

### Target Files to Create/Modify

#### 1. `./src/protocol.py` (Modify)
*   **Type / Scope** : Parseur binaire WitMotion (Python).
*   **Proposed Changes** :
    *   Ajouter les champs optionnels `seq_num: Optional[int] = None` et `source_ts: Optional[float] = None` à la dataclass `SensorData` (sans modifier `to_dict()` ni l'ordre des colonnes CSV existantes).
    *   Compléter `_parse_11byte_packet` pour décoder le type `0x59` (quaternions 11 octets : `q0, q1, q2, q3 = struct.unpack('<hhhh', payload)` divisés par `32768.0`), actuellement listé ligne 157 mais ignoré dans le parseur.
    *   Ajouter une méthode utilitaire `build_config_commands(profile: SensorProfile) -> List[bytes]` générant les séquences WitMotion (`Unlock 0x68`, registre taux `0x03` pour 50 Hz `0x08` / 100 Hz `0x09`, registre contenu `0x02` pour `0x61` ou `0x61+0x59`, `Save 0x00`).

#### 2. `./src/telemetry_source.py` (Create)
*   **Type / Scope** : Abstraction de couche d'acquisition (Python).
*   **Proposed Changes** :
    *   Définir l'énumération `SensorProfile` (`HZ50_0X61`, `HZ100_0X61`, `HZ50_0X61_QUAT`) et la classe abstraite `TelemetrySource` (`start()`, `stop()`, `configure_sensor(profile)`, `register_lossless_callback(cb)`, `register_status_callback(cb)`).
    *   Définir la dataclass `TelemetryPacket(raw_bytes: bytes, seq_num: Optional[int], source_ts: float, rssi: Optional[int])` garantissant un contrat uniforme entre BLE direct, ESP32 UDP et relecture CSV.

#### 3. `./src/ble_manager.py` (Modify)
*   **Type / Scope** : Gestionnaire BLE direct PC (Python / Bleak).
*   **Proposed Changes** :
    *   Faire implémenter `TelemetrySource` par `BLEManager` (ou exposer une façade `DirectBLESource` s'appuyant sur `BLEManager`).
    *   Ajouter `register_lossless_callback(cb)` directement sur les trames décodées par `self.parser` (thread asyncio BLE, **avant** `_on_parsed_data` et `GLib.idle_add`) afin que l'enregistreur et le moteur DSP reçoivent 100 % des trames sans écrasement.
    *   Ajouter `configure_sensor(profile: SensorProfile)` envoyant les commandes registres via `_async_send`, avec repli explicite en lecture seule si `can_write_gatt` passe à `False` (`INSUFFICIENT_AUTHORIZATION`).

#### 4. `./src/esp32_udp_source.py` (Create)
*   **Type / Scope** : Récepteur réseau UDP pour le relais ESP32 (Python / `socket` + `threading`).
*   **Proposed Changes** :
    *   Implémenter `ESP32UDPSource(TelemetrySource)` écoutant sur `0.0.0.0:5555` (port configurable) dans un thread dédié non bloquant.
    *   Valider et décoder l'enveloppe binaire (`magic=0x5754`, `seq: uint32`, `esp_ts_us: uint64`, `rssi: int8`, `payload_len: uint8`, `payload: bytes`), transmettre `payload` à `WitMotionParser.feed()` et enrichir chaque `SensorData` avec `seq_num`, `source_ts` et `rssi`.
    *   Supporter l'envoi d'une commande de profil capteur vers l'ESP32 (`192.168.4.1:5556`) pour relayer `configure_sensor(profile)` vers le WT9011DCL.

#### 5. `./src/csv_replay_source.py` (Create)
*   **Type / Scope** : Source de relecture hors-ligne (Python).
*   **Proposed Changes** :
    *   Implémenter `CSVReplaySource(TelemetrySource)` lisant les fichiers CSV produits par `DataRecorder` (`Timestamp_Epoch`, `Accel_*`, `Gyro_*`, `Roll/Pitch/Yaw`, `Quat_*`) et émettant des `SensorData` à vitesse `1×` (temps réel) ou `max` (analyse rapide hors-ligne).

#### 6. `./src/recorder.py` (Modify)
*   **Type / Scope** : Enregistreur CSV (Python).
*   **Proposed Changes** :
    *   Protéger `start_recording()`, `add_sample()` et `stop_recording()` par un `threading.Lock` afin qu'il puisse être alimenté directement depuis le thread d'acquisition sans perte (et non plus depuis le thread GTK).

#### 7. `./src/equine/__init__.py` et `./src/equine/models.py` (Create)
*   **Type / Scope** : Modèles de données du domaine équin (Python).
*   **Proposed Changes** :
    *   Définir les énumérations `Gait` (`HALT`, `WALK`, `TROT`, `CANTER`, `UNKNOWN`), `TrackContext` (`STRAIGHT`, `LEFT_TURN`, `RIGHT_TURN`), `CanterLead` (`LEFT`, `RIGHT`, `UNKNOWN`), `SignalState` (`OK`, `DEGRADED`, `GIRTH_SLIP`), `BaselineState` (`LEARNING`, `NORMAL`, `WARNING`, `ALERT`).
    *   Définir la dataclass immuable `LocomotionSnapshot` (allure, contexte de piste, pied de galop, confiance pied de galop, drapeau `is_counter_canter`, indice de symétrie courant, z-score vs historique, état référence `X/5`, drapeaux `signal_state` et `diagonal_bias_unisolated`, fréquence réelle `hz`, taux de perte `packet_loss_pct`).

#### 8. `./src/equine/quality.py` (Create)
*   **Type / Scope** : Contrôle qualité du flux DSP (Python).
*   **Proposed Changes** :
    *   Implémenter `SignalQualityMonitor` calculant sur une fenêtre de 4 s la fréquence effective `hz` et le taux de perte `packet_loss_pct` (à partir de `seq_num` si présent, sinon des écarts `Δt` > `2.5 / fs`). Déclenche `SignalState.DEGRADED` si `hz < 35.0` ou `packet_loss_pct > 3.0`.

#### 9. `./src/equine/calibration.py` (Create)
*   **Type / Scope** : Calibration 3D et détection de glissement de sangle (Python / NumPy).
*   **Proposed Changes** :
    *   Implémenter `MountingCalibrator` : collecte 3 s à l'arrêt pour calculer la matrice de rotation $R_0$ alignant la gravité moyenne sur $+Z$ (ou utilise le quaternion courant si `50Hz_0x61_Quat` est actif).
    *   Fournir `transform(sample: SensorData) -> AnatomicalSample` (accélération linéaire et vitesses angulaires dans le repère cheval).
    *   Sur les segments `STRAIGHT`, ré-estimer l'axe longitudinal $+X$ par ACP horizontale et surveiller l'écart angulaire de gravité moyenne ; si dérive $> 7^\circ$ soutenue sur 3 segments, lever `SignalState.GIRTH_SLIP`.

#### 10. `./src/equine/segmentation.py` (Create)
*   **Type / Scope** : Segmentation ligne droite / courbes (Python / NumPy).
*   **Proposed Changes** :
    *   Implémenter `TrackSegmenter` : filtre passe-bas 0,8 Hz (paramétré dynamiquement par `fs`) sur $\omega_z$ anatomique, avec hystérésis autour de $\pm 8^\circ/\text{s}$ pour classer `STRAIGHT`, `LEFT_TURN`, `RIGHT_TURN`.

#### 11. `./src/equine/gait.py` (Create)
*   **Type / Scope** : Détection d'allure (Python / NumPy).
*   **Proposed Changes** :
    *   Implémenter `GaitClassifier` sur fenêtre glissante de 2,5 s (pas 0,25 s) : filtre passe-bande 0,5–12 Hz sur $a_z'$, calcul RMS et autocorrélation normalisée (fréquence dominante et ratio des pics $T/2$ vs $T$), puis vote majoritaire court (0,5 s) pour émettre `HALT`, `WALK`, `TROT` ou `CANTER`.

#### 12. `./src/equine/canter_lead.py` (Create)
*   **Type / Scope** : Détection du pied de galop et contre-galop (Python / NumPy).
*   **Proposed Changes** :
    *   Implémenter `CanterLeadDetector` actif après 1,5 s de `CANTER` continu : corrélation croisée entre $a_z'$, $a_y'$ et roulis/tangage sur 2 à 3 foulées pour renvoyer `(CanterLead, confidence)` et calculer `is_counter_canter` par confrontation avec `TrackContext` (`confidence >= 0.75`).

#### 13. `./src/equine/symmetry.py` (Create)
*   **Type / Scope** : Symétrie au trot, filtrage du biais diagonal et dérive historique (Python / NumPy).
*   **Proposed Changes** :
    *   Implémenter `SymmetryAnalyzer` sur segments `TROT` + `STRAIGHT` ($\ge 4$ foulées) : extraction des deux demi-foulées par pic de $a_z'$, calcul de l'indice signé $SI$.
    *   Maintenir deux accumulateurs par diagonal / sens d'entrée : si les deux diagonaux sont présents dans la séance, moyenner pour annuler le biais du trot enlevé ; sinon positionner `diagonal_bias_unisolated = True` et bloquer l'alerte de dérive.
    *   Calculer le z-score par rapport aux statistiques de référence (`mean`, `std`, `session_count`) issues de `HorseStore` ; alerte `ALERT` si `session_count >= 5` et $|z| > 2.0$ sur $\ge 3$ segments valides consécutifs.

#### 14. `./src/equine/engine.py` (Create)
*   **Type / Scope** : Orchestrateur temps réel DSP (Python / `queue.Queue` + `threading`).
*   **Proposed Changes** :
    *   Implémenter `EquineLocomotionEngine` consommant les trames sans perte depuis un tampon thread-safe, exécutant les modules 8 à 13 en séquence, agrégeant les métriques de fin de séance pour `HorseStore`, et poussant un `LocomotionSnapshot` décimé (5–10 Hz) vers l'UI.

#### 15. `./src/storage/horse_store.py` (Create)
*   **Type / Scope** : Persistance locale multi-chevaux (Python / `sqlite3`).
*   **Proposed Changes** :
    *   Initialiser et migrer `~/.local/share/wt9011dcl-gnome/equine.db` avec les tables `horses`, `sessions` et `session_metrics`.
    *   Exposer le CRUD des profils chevaux (`list_horses`, `create_horse`, `update_horse`, `delete_horse`), l'enregistrement de séance (`save_session`), et le calcul de référence glissante (`get_horse_baseline(horse_id, window=10) -> BaselineStats(session_count, si_mean, si_std)`).

#### 16. `./src/ui/coach_view.py` (Create)
*   **Type / Scope** : Vue GTK4/Libadwaita dédiée au coach (Python).
*   **Proposed Changes** :
    *   Implémenter `CoachView(Gtk.Box)` sans Matplotlib : sélecteur de cheval (+ fenêtre modale CRUD profils), sélecteur de source (`BLE direct`, `ESP32 UDP`, `Relecture CSV`), sélecteur de profil capteur (`50Hz_0x61`, `100Hz_0x61`, `50Hz_0x61_Quat`), boutons Calibration (3 s) et Séance (Démarrer/Arrêter).
    *   Afficher en grands caractères contrastés : carte Allure, carte Piste + Pied de galop (avec bandeau alerte Contre-galop), jauge Symétrie vs Historique (ou badge `Apprentissage référence X/5`), et barre d'état qualité signal (`Hz`, `% perte`, alertes `Glissement sangle` / `Biais diagonal`).

#### 17. `./src/ui/window.py` (Modify)
*   **Type / Scope** : Fenêtre principale Libadwaita (Python).
*   **Proposed Changes** :
    *   Instancier `HorseStore`, `ESP32UDPSource`, `CSVReplaySource`, `EquineLocomotionEngine` et `CoachView`.
    *   Brancher `DataRecorder.add_sample` et `EquineLocomotionEngine.enqueue` sur le callback **sans perte** de la source active (au lieu du callback UI décimé `_on_sensor_data`).
    *   Ajouter `CoachView` en première page de `self.view_stack` (`"coach"`, `"Mode Coach"`) tout en conservant les 7 pages existantes, et arrêter proprement le thread DSP et la source réseau dans `_on_close_request`.

#### 18. `./main.py` (Modify)
*   **Type / Scope** : Point d'entrée application (Python).
*   **Proposed Changes** :
    *   Ajouter l'action `app.goto_coach` dans `_setup_actions` pour naviguer vers la vue Coach depuis le menu principal.

#### 19. `./style.css` (Modify)
*   **Type / Scope** : Feuille de style GTK4 (CSS).
*   **Proposed Changes** :
    *   Ajouter les classes CSS à fort contraste pour la vue Coach (`.coach-gait-label`, `.coach-badge-ok`, `.coach-badge-warn`, `.coach-badge-alert`, `.coach-counter-canter-banner`).

#### 20. `./firmware/esp32_relay/platformio.ini` et `./firmware/esp32_relay/src/main.cpp` (Create)
*   **Type / Scope** : Firmware pont matériel ESP32-C3/S3 (C++ / PlatformIO / NimBLE).
*   **Proposed Changes** :
    *   `platformio.ini` : cibler `esp32-c3-devkitm-1` et `esp32-s3-devkitc-1` avec dépendance `h2zero/NimBLE-Arduino`.
    *   `src/main.cpp` : démarrer un SoftAP WPA2 (`WT9011-Relay`, IP `192.168.4.1`), scanner/connecter le WT9011DCL en BLE, s'abonner aux UUIDs Notify (`ffe1`/`ffe4`/`fff1`/`ffe9`), encapsuler chaque notification dans le datagramme UDP (`0x5754 + seq + esp_ts_us + rssi + len + payload`) vers le port `5555`, et relayer toute commande de configuration reçue sur UDP `5556` vers la caractéristique GATT Write du capteur.

#### 21. `./tests/` (Create)
*   **Type / Scope** : Suite de tests unitaires et d'intégration (`pytest`).
*   **Proposed Changes** :
    *   `./tests/test_protocol_0x59.py` : vérifier le décodage 11 octets `0x59` et la génération des commandes de profils (`50Hz_0x61`, `100Hz_0x61`, `50Hz_0x61_Quat`).
    *   `./tests/test_esp32_udp_source.py` : tester le décodage de l'enveloppe UDP, la détection de paquets perdus (`Δseq > 1`) et la résilience aux paquets malformés.
    *   `./tests/test_equine_pipeline.py` : générer des signaux synthétiques calibrés (arrêt, pas, trot symétrique, trot asymétrique, trot enlevé sur 1 vs 2 diagonaux, galop pied gauche/droit, contre-galop, courbe gauche/droite, glissement de sangle `> 7°`) et vérifier les seuils de détection et les garde-fous.
    *   `./tests/test_horse_store.py` : vérifier le CRUD SQLite, l'isolation multi-chevaux, le seuil d'activation à 5 séances et le calcul de la référence glissante.
    *   `./tests/test_csv_replay.py` : vérifier la relecture sans perte d'un fichier CSV au format `DataRecorder` dans `EquineLocomotionEngine`.

#### 22. `./README.md` et `./DEVELOPER_GUIDE.md` (Modify)
*   **Type / Scope** : Documentation projet (Markdown).
*   **Proposed Changes** :
    *   `README.md` : documenter le Mode Coach, la fixation recommandée sur la sangle au sternum, le choix de source (BLE direct vs ESP32 SoftAP vs CSV) et les profils d'acquisition.
    *   `DEVELOPER_GUIDE.md` : documenter l'architecture `TelemetrySource`, le protocole UDP ESP32, le pipeline DSP `src/equine/` et le schéma SQLite `equine.db`.

### Verification Plan

*   **Compilation/Build** :
    *   Python : vérification syntaxique (`python3 -m compileall main.py src tests`) et lancement headless de validation des imports GTK4/NumPy.
    *   Firmware ESP32 : compilation PlatformIO (`cd firmware/esp32_relay && pio run`) pour les environnements ESP32-C3 et ESP32-S3.
*   **Unit Tests** : `pytest tests/ -v` couvrant le parseur `0x59`, le décodeur UDP, les 6 modules DSP équins sur signaux synthétiques, la relecture CSV et le magasin SQLite.
*   **Static Analysis & Linting** : `ruff check src/ tests/ main.py` (zéro erreur bloquante).
*   **Test Coverage Requirement** : `pytest --cov=src --cov-report=term-missing` avec couverture minimale de **80 %** sur `src/equine/`, `src/storage/`, `src/esp32_udp_source.py`, `src/csv_replay_source.py` et les ajouts dans `src/protocol.py`.
*   **E2E / Integration & Validation Terrain** :
    *   Test d'intégration automatisé : relecture d'un CSV complet de 5+1 séances à travers `CSVReplaySource` → `EquineLocomotionEngine` → `HorseStore`, vérifiant 0 trame perdue et le basculement de `LEARNING_BASELINE (5/5)` vers `ALERT` sur une 6e séance asymétrique.
    *   Test matériel en boucle : WT9011DCL → ESP32 SoftAP → `ESP32UDPSource` à 50 Hz et 100 Hz sur 10 minutes vérifiant perte `< 1 %` et latence UI `< 150 ms`.
    *   Validation terrain (Question ouverte 1) : comparaison des sorties d'allure (`< 5 %`), sens de piste (`< 5 %`) et pied de galop (`< 10 %`) contre vidéo synchronisée annotée par le coach.

--------------------------------------------------------------------------------

*Drafted with EGM*
