# Provisionnement Clé-en-Main d'un ESP32-S3 / ESP32-C3 Vierge dans `wt9011dcl-gnome`

*   **Author:** smilebob
*   **Status:** Proposed (Revised after Stage 5–7 Review)
*   **Date:** 2026-12-22

--------------------------------------------------------------------------------

## Overview

Ce document décrit l'ajout d'un flux complet de provisionnement matériel permettant à un utilisateur non-technicien (coach équestre) de transformer un **ESP32-S3 ou ESP32-C3 vierge** en relais Wi-Fi opérationnel pour `wt9011dcl-gnome`, **sans aucune ligne de commande**. L'opération s'effectue depuis un assistant graphique modal intégré à l'application GTK4/Libadwaita, doublé d'un outil CLI partageant le même cœur Python (`src/esp32_setup/`) pour les utilisateurs avancés. Les firmwares précompilés (S3 + C3, images complètes et app-only) sont produits par GitHub Actions et téléchargés depuis GitHub Releases avec vérification SHA-256 et cache local hors-ligne.

## The Problem

Aujourd'hui, utiliser le relais ESP32 (`firmware/esp32_relay/`) sur une carte neuve impose une chaîne d'étapes réservées à un développeur embarqué :

1. **Compilation C++ locale obligatoire** : aucun binaire `.bin` précompilé n'est publié ; l'utilisateur doit installer PlatformIO, créer un fichier `secrets.h` et compiler le firmware en ligne de commande.
2. **Identifiants Wi-Fi figés à la compilation** : `main.cpp` lit `WIFI_AP_SSID` et `WIFI_AP_PASS` dans `secrets.h` (ou retombe sur un mot de passe par défaut `CHANGE_ME_WPA2_PASS`). Un binaire générique précompilé ne permet pas d'attribuer un mot de passe unique par carte, et un SSID identique (`WT9011-Relay`) provoque des collisions entre deux coachs dans le même centre équestre.
3. **Frictions système Linux non gérées** : sur un poste GNOME standard, `/dev/ttyACM0` et `/dev/ttyUSB0` renvoient `PermissionError` (`dialout`), `ModemManager` capture les périphériques Espressif natifs pendant 5 à 15 s au branchement, et NetworkManager coupe les points d'accès sans Internet faute de `ipv4.never-default yes`.
4. **Pièges matériels sans diagnostic** : un câble USB-C « charge uniquement », le mauvais port sur un ESP32-S3 double-port ou un échec d'auto-reset bootloader laissent l'utilisateur bloqué sans message exploitable. De plus, l'ESP32 reste muet sur UDP tant qu'aucun capteur WT9011DCL n'est allumé, empêchant de tester le relais sur le bureau.

La solution proposée supprime toute compilation côté utilisateur, détecte automatiquement si la carte est vierge ou déjà configurée (`esptool read_flash`), génère sur le PC hôte une partition NVS unique (`WT9011-Relay-XXXX` + mot de passe WPA2 aléatoire) via le paquet officiel `esp-idf-nvs-partition-gen`, la flashe en une seule passe `esptool`, automatise les permissions `udev` (un seul prompt `pkexec` si nécessaire) et le profil NetworkManager (`nmcli`), et valide la liaison par un accusé UDP `WTHB` → `WTOK`.

## Goals

*   **Zéro ligne de commande pour l'utilisateur non-technicien** : assistant modal GTK4/Libadwaita guidant de bout en bout (branchement USB + diagnostic câble/port, permissions `udev` / `ModemManager`, détection automatique puce S3/C3 et état vierge vs déjà configuré, téléchargement + SHA-256 + cache local, flash + NVS unique, configuration Wi-Fi NetworkManager + identifiants copiables, test UDP `WTHB` → `WTOK`).
*   **Outil CLI partageant le même cœur** : `python3 -m src.esp32_setup` exposant les mêmes étapes (`--mode auto|setup|update|nvs-only`, détection, téléchargement, flash, test UDP) pour les utilisateurs avancés et le débogage.
*   **Build CI reproductible sur GitHub Actions** : compilation automatique sur tag `firmware-vX.Y.Z` (et déclenchement manuel) avec `espressif32@6.9.0` épinglé, mode flash `dio` et table de partitions `min_spiffs.csv` (1,9 Mo par slot `app0`/`app1`, compatible 4 Mo), publiant sur GitHub Releases (`smilebob/wt9011dcl-gnome`) les binaires `merged` (`0x0`) et `app-only` (`0x10000`) pour ESP32-S3 et ESP32-C3 + `SHA256SUMS.txt`.
*   **Provisionnement NVS en une seule passe `esptool` (zéro protocole série C++)** : génération côté PC de la partition binaire NVS (`0x9000`, 20 Ko) via `esp-idf-nvs-partition-gen` à partir de la MAC eFuse lue par `esptool`, tout en préservant les identifiants lors d'une mise à jour firmware (`app-only` à `0x10000`).
*   **Sécurité par défaut** : suppression de tout mot de passe SoftAP par défaut dans les builds release (l'ESP32 reste en attente sans ouvrir de SoftAP si la NVS est vide) ; règle `udev` statique incluant `TAG+="uaccess"` et `ENV{ID_MM_DEVICE_IGNORE}="1"`.
*   **Mode d'emploi illustré** : guide pas-à-pas illustré (choix câble/port USB, voyant, étapes de l'assistant, connexion Wi-Fi) intégré dans `docs/USER_GUIDE.md` et lié depuis `HelpView`.

## Non-Goals

*   **Mises à jour OTA en Wi-Fi** : le flash et la mise à jour se font uniquement par câble USB en v1 (la table `min_spiffs.csv` conserve toutefois deux slots `app0`/`app1` pour v2).
*   **Appairage BLE par adresse MAC fixe du capteur WT9011DCL** : hors périmètre v1 (NVS étant un magasin clé-valeur sans schéma figé, une clé `ble_mac` pourra être ajoutée en v2 sans migration).
*   **Support Windows, macOS, sandbox Flatpak ou modules ESP32-S3 Octal-Flash (OPI)** : la v1 cible Linux GNOME natif (`udev` + NetworkManager) et les cartes S3/C3 Quad-SPI standard (`dio`, ≥ 4 Mo).
*   **Partage par QR code Wi-Fi** : reporté en amélioration future (sous Linux GNOME, `nmcli` configure automatiquement le PC et les identifiants copiables suffisent en repli).
*   **Mode Wi-Fi client (STA) ou sous-réseau IP personnalisé** : le relais reste en SoftAP `192.168.4.1` UDP `5555` unidirectionnel (hormis l'ACK `WTOK` de 4 octets).

## Open Questions

*   Aucune question bloquante ouverte (la politique de re-flash est résolue par auto-détection `read_flash` sur `0x8000`/`0x9000`).

## Critical User Journeys (CUJs)

### CUJ 1 : Premier provisionnement d'un ESP32-S3 vierge (zéro terminal)

*   **Given** : Un coach possède un PC Linux GNOME connecté à Internet et un ESP32-S3 vierge avec un câble USB-C données ; aucune règle `udev` n'est encore installée.
*   **When** : Le coach ouvre `wt9011dcl-gnome`, clique sur **Configurer un relais ESP32** (depuis le menu `☰` ou `CoachView`), branche l'ESP32 lorsque l'assistant le demande, accepte l'unique fenêtre graphique de mot de passe système (`pkexec`) pour autoriser le port USB, puis clique sur **Installer le relais**.
*   **Then** : L'assistant détecte automatiquement l'ESP32-S3, sa MAC eFuse et son état vierge, télécharge et vérifie (SHA-256) `esp32-s3-merged.bin` depuis GitHub Releases (et le met en cache local), génère la partition NVS (`WT9011-Relay-XXXX` + mot de passe WPA2 aléatoire) via `esp-idf-nvs-partition-gen`, flashe firmware + NVS en une seule passe `esptool`, attend l'apparition du SoftAP (`nmcli device wifi rescan`), crée et active le profil NetworkManager (`ipv4.never-default yes`), affiche le SSID et le mot de passe copiables, et confirme **« Relais prêt ! »** via l'ACK UDP `WTHB` → `WTOK`.

### CUJ 2 : Diagnostic d'un câble USB-C « charge uniquement » ou contention `ModemManager`

*   **Given** : Le coach branche son ESP32 avec un câble USB-C sans fils de données (ou sur un poste `dialout` sans règle `udev` où `ModemManager` sonde `/dev/ttyACM0`).
*   **When** : L'assistant surveille l'apparition d'un nouveau port série pendant 5 secondes, puis tente la synchronisation `esptool`.
*   **Then** : Si aucun port n'apparaît, l'assistant affiche le diagnostic « câble charge-only ou mauvais port USB-C » avec bouton **Réessayer**. Si le port est occupé (`EBUSY`/timeout) par `ModemManager`, l'assistant réessaie automatiquement avec backoff jusqu'à 15 s (en affichant « Attente libération du port USB… ») avant de proposer l'installation de la règle `udev` (avec débranchement/rebranchement) ou l'aide `BOOT` + `RST`.

### CUJ 3 : Mise à jour firmware automatique ou en ligne de commande (utilisateur avancé)

*   **Given** : Un ESP32 déjà configuré (`WT9011-Relay-XXXX`) est rebranché en USB pour une mise à jour firmware (en ligne ou hors-ligne depuis un `.bin` en cache).
*   **When** : L'assistant lit l'en-tête de table de partitions (`0x8000`) et la page 0 NVS (`0x9000`) (ou l'utilisateur avancé exécute `python3 -m src.esp32_setup --mode update --bin ~/.cache/.../esp32-s3-app.bin`).
*   **Then** : L'assistant détecte automatiquement que la carte est déjà provisionnée et sélectionne **Mise à jour firmware (conserver le Wi-Fi)** (avec action secondaire « Réinitialiser le Wi-Fi »). Seule l'image `app-only` est flashée à `0x10000` (la partition NVS `0x9000` reste intacte) et le profil NetworkManager existant continue de fonctionner sans reconfiguration.

## Technical Plan (Architecture)

### 1. Vue d'ensemble et flux de bout en bout

L'architecture repose sur un **cœur Python sans dépendance GTK (`src/esp32_setup/`)** consommé à la fois par l'assistant modal GTK4 (`src/ui/esp32_wizard.py`) et par le point d'entrée CLI (`python3 -m src.esp32_setup`). Le provisionnement Wi-Fi est fusionné dans la passe `esptool` en patchant la partition NVS (20 Ko à l'offset `0x9000`) dans une copie temporaire (`0600`) de `merged.bin` avant écriture, ce qui supprime tout protocole série C++ et toute dépendance USB-CDC/UART0.

```text
[GitHub Actions CI (tag firmware-vX.Y.Z)]
  |-- PlatformIO (espressif32@6.9.0, DIO, 4MB min_spiffs.csv)
  v
[GitHub Releases: smilebob/wt9011dcl-gnome]
  |-- esp32-s3-merged.bin, esp32-s3-app.bin
  |-- esp32-c3-merged.bin, esp32-c3-app.bin
  |-- SHA256SUMS.txt
  v (HTTPS allowlist + vérif SHA-256 -> cache $XDG_CACHE_HOME/wt9011dcl-gnome/firmware/)
[src/esp32_setup/ (Cœur partagé GUI + CLI)]
  |-- udev_helper.py      : diff ports /dev/tty{ACM,USB}*, pkexec helper statique unique
  |-- release_client.py   : fetch GitHub Releases (ETag + cache fallback), vérif SHA-256
  |-- nvs_builder.py      : wrapper esp-idf-nvs-partition-gen + détecteur état NVS 0x8000/0x9000
  |-- flasher.py          : sous-processus esptool (S3/C3, MAC, backoff ModemManager, patch 0x9000)
  |-- wifi_provisioner.py : nmcli rescan + profil (ipv4.never-default yes) + sonde WTHB->WTOK
  v
[ESP32-S3 / ESP32-C3 (firmware/esp32_relay/src/main.cpp)]
  |-- Lit Preferences("wt9011"): ssid, pass (refuse SoftAP si vide en build release)
  |-- Répond "WTOK" (4B) sur réception de "WTHB" (UDP 5555) pour validation sans capteur cheval
```

### 2. Build CI Reproductible & Format des Releases (`.github/workflows/build-esp32-firmware.yml`)

*   Déclenchement sur push de tag `firmware-v*` et `workflow_dispatch`.
*   `firmware/esp32_relay/platformio.ini` épingle `platform = espressif32@6.9.0`, impose `board_build.flash_mode = dio`, `board_build.partitions = min_spiffs.csv` (table 4 Mo : bootloader `0x0`, table partitions `0x8000`, **NVS `0x9000` taille `0x5000` = 20 Ko**, `otadata` `0xe000`, **app0 `0x10000` taille `0x1E0000` = 1,9 Mo**, `app1` `0x1F0000`), et définit `-DWT9011_RELEASE_BUILD=1` sur les environnements release.
*   Un script post-build (`firmware/esp32_relay/scripts/merge_firmware.py`) appelle `esptool merge_bin` pour produire pour chaque cible (`esp32-s3`, `esp32-c3`) :
    *   `esp32-<chip>-merged.bin` (image complète démarrant à `0x0`, pour première installation),
    *   `esp32-<chip>-app.bin` (binaire applicatif seul, flashé à `0x10000` lors des mises à jour sans toucher à la NVS `0x9000`), et vérifie que la taille applicative reste `< 90 %` du slot `app0`.
*   Le workflow calcule `SHA256SUMS.txt` sur les 4 binaires et publie la GitHub Release.

### 3. Firmware ESP32 : Lecture NVS & Accusé UDP (`firmware/esp32_relay/src/main.cpp`)

*   Au `setup()`, ouvre `Preferences prefs; prefs.begin("wt9011", true);` et lit les clés `ssid` et `pass`.
*   **Sécurité vierge** : si `WT9011_RELEASE_BUILD` est défini et que `ssid` ou `pass` est vide (ou `pass.length() < 8`), l'ESP32 **n'ouvre pas de SoftAP**, journalise `[WiFi] Unprovisioned: flash NVS partition` et reste en attente. En build dev local (sans `WT9011_RELEASE_BUILD`), le repli `secrets.h` reste disponible pour les développeurs.
*   **Validation bout-en-bout (`WTHB` → `WTOK`)** : dans `poll_udp_heartbeat()`, à chaque réception de `b"WTHB"` sur UDP `5555`, l'ESP32 enregistre `peer_ip`/`peer_port` et renvoie immédiatement 4 octets `b"WTOK"` en unicast vers ce pair. `src/esp32_udp_source.py` expose `HEARTBEAT_ACK_PAYLOAD = b"WTOK"` et ignore ces datagrammes sans incrémenter `malformed_count`.

### 4. Génération NVS sur l'Hôte & Flash en Une Seule Passe (`src/esp32_setup/`)

*   **Détection câble, permissions & `ModemManager` (`udev_helper.py`)** :
    *   Compare `/dev/ttyACM*` et `/dev/ttyUSB*` avant et après branchement ; si aucun port n'apparaît sous 5 s, remonte un diagnostic structuré (« câble charge-only ou mauvais port USB-C »).
    *   Teste `os.access(port, os.R_OK | os.W_OK)`. En cas de `EACCES` (ou si la contention `ModemManager` persiste sans règle installée), exécute **un seul** appel `pkexec` sur un script statique sans argument variable (`scripts/install_udev_rule.sh`) qui copie `resources/99-wt9011-esp32.rules` (`TAG+="uaccess"`, `ENV{ID_MM_DEVICE_IGNORE}="1"` pour VIDs `303a`, `10c4`, `1a86`, `0403`) dans `/etc/udev/rules.d/`, puis exécute `udevadm control --reload-rules` et `udevadm trigger --subsystem-match=tty --subsystem-match=usb`.
*   **Générateur NVS v2 & détection d'état (`nvs_builder.py`)** :
    *   Encapsule le paquet officiel Espressif **`esp-idf-nvs-partition-gen`** (Apache-2.0, pur Python) pour générer la partition NVS v2 de 20 Ko (`0x5000` octets) contenant le namespace `"wt9011"` et les clés `"ssid"` (`WT9011-Relay-XXXX`, `XXXX` = 4 derniers hex de la MAC eFuse) et `"pass"` (16 caractères alphanumériques générés via `secrets.choice`).
    *   Fournit `is_board_provisioned(part_header_32b: bytes, nvs_page0_4k: bytes) -> bool` vérifiant le magic table de partitions ESP-IDF (`0xAA 0x50` à `0x8000`) et la présence d'une page 0 NVS active contenant le namespace `"wt9011"` (pour router automatiquement vers Première installation vs Mise à jour).
*   **Flash via sous-processus `esptool` (`flasher.py`)** :
    *   Invoque `sys.executable -m esptool` (dépendance cœur `esptool>=4.7,<5` dans `pyproject.toml`, annulable par `SIGTERM`).
    *   Sur `/dev/ttyACM*`, applique une boucle de réessai avec backoff (jusqu'à 15 s) en cas d'erreur `EBUSY` / timeout de synchronisation afin d'absorber la fenêtre de sondage `ModemManager` des utilisateurs `dialout` sans exiger `pkexec`.
    *   Étape 1 : `chip_id` + `read_mac` + `read_flash 0x8000 32` + `read_flash 0x9000 4096` → identifie `esp32-s3` ou `esp32-c3`, la MAC eFuse et l'état `is_provisioned`.
    *   Étape 2 (`setup`) : copie `esp32-<chip>-merged.bin` dans un fichier temporaire créé avec permissions `0600` dans `$XDG_RUNTIME_DIR` (nettoyé en `try/finally`), écrit les 20 Ko NVS à l'offset `0x9000`, et exécute `write_flash --chip <chip> --flash_mode dio --flash_size 4MB 0x0 <temp_patched.bin>`. (`--chip` empêche également de flasher un `.bin` hors-ligne incompatible.)
    *   Étape 2 (`update`) : refuse d'exécuter si la carte est détectée vierge (sauf `--force` en CLI) ; sinon exécute `write_flash --chip <chip> --flash_mode dio --flash_size 4MB 0x10000 <app.bin>` sans toucher à `0x9000`.
    *   Étape 2 (`nvs-only`, CLI / bouton « Réinitialiser le Wi-Fi ») : flashe uniquement les 20 Ko NVS à `0x9000`.
*   **Téléchargement & Cache (`release_client.py`)** :
    *   Liste blanche stricte d'hôtes HTTPS autorisés (y compris après redirection 302) : `github.com`, `api.github.com`, `objects.githubusercontent.com`, `release-assets.githubusercontent.com`.
    *   Utilise `ETag` en cache local pour éviter la limite API anonyme (60 req/h) et bascule sur le cache `$XDG_CACHE_HOME/wt9011dcl-gnome/firmware/` en cas d'HTTP 403 ou d'absence de réseau.
*   **Provisionnement Wi-Fi & Sonde UDP (`wifi_provisioner.py`)** :
    *   Après le flash, lance `nmcli device wifi rescan` en boucle (timeout 15 s) jusqu'à détection du SSID `<ssid>` (sinon affiche l'aide « appuyez sur `RST` ou débranchez/rebranchez l'ESP32 »).
    *   Crée/met à jour le profil `<ssid>` via `nmcli` (liste d'arguments fixe, zéro shell) avec `wifi-sec.key-mgmt wpa-psk`, `ipv4.never-default yes`, `connection.autoconnect no`, puis `nmcli con up <ssid>`. Si `nmcli` est absent, affiche SSID + mot de passe copiables.
    *   Importe `HEARTBEAT_PAYLOAD` (`b"WTHB"`) et `HEARTBEAT_ACK_PAYLOAD` (`b"WTOK"`) depuis `src/esp32_udp_source.py` et sonde `192.168.4.1:5555` (5 tentatives / 5 s) pour valider **« Relais prêt ! »**.

### 5. Assistant Modal GTK4 (`src/ui/esp32_wizard.py`) & CLI (`src/esp32_setup/__main__.py`)

*   **Assistant GTK4 (`Adw.Window` modal)** en français, lié à l'action `app.open_esp32_wizard` (utilisée via `set_action_name("app.open_esp32_wizard")` depuis le menu principal `☰`, un bouton dédié dans `CoachView` quand la source `esp32_udp` est sélectionnée, et un bouton dans `HelpView`).
*   Flux linéaire en 5 écrans (`Gtk.Stack`) : (1) Branchement USB & diagnostic câble/permissions, (2) Détection puce + état vierge/configuré + téléchargement/cache/fichier local, (3) Progression flash + aide `BOOT`/`RST` + bouton Annuler, (4) Connexion Wi-Fi `nmcli` + SSID et mot de passe copiables, (5) Test UDP `WTHB` → `WTOK` (« Relais prêt ! »).
*   **CLI (`python3 -m src.esp32_setup`)** : expose `--mode auto|setup|update|nvs-only`, `--port`, `--bin`, `--no-wifi`, `--probe-only`, `--install-udev`, `--force`.

## Risks & Mitigations

| Risque / Mode de défaillance | Impact | Mitigation |
| :--- | :--- | :--- |
| **Capture `/dev/ttyACM*` par `ModemManager`** | Échec de synchronisation `esptool` pendant 5–15 s | Backoff automatique jusqu'à 15 s sur `/dev/ttyACM*` + `ENV{ID_MM_DEVICE_IGNORE}="1"` dans `99-wt9011-esp32.rules` + invite débrancher/rebrancher si le port reste verrouillé. |
| **Câble USB-C « charge uniquement » ou mauvais port S3** | Aucun port série détecté | Diff avant/après branchement dans l'écran 1 avec message visuel explicite + aide `BOOT`/`RST`. |
| **Coupure Internet pendant le setup ou HTTP 403 GitHub (60 req/h)** | Impossible de télécharger le `.bin` | Ordre strict (téléchargement avant bascule Wi-Fi), en-tête `ETag`, cache XDG local et sélection `.bin` hors-ligne. |
| **Corruption de téléchargement ou binaire incompatible** | Flash d'un binaire corrompu ou mauvaise puce | Vérification SHA-256 obligatoire contre `SHA256SUMS.txt` sur fichier temporaire avant renommage atomique en cache ; validation `--chip <chip>` dans `esptool`. |
| **Saturation mémoire flash `app0` (WiFi + NimBLE + Preferences)** | Échec de linkage CI ou blocage futures évolutions | Table `min_spiffs.csv` (1,9 Mo par slot `app0`/`app1`) + vérification CI `< 90 %` de la taille du slot. |
| **Élévation `pkexec` abusive ou prompts multiples** | Risque sécurité ou 3 prompts Polkit | Un seul script statique `scripts/install_udev_rule.sh` sans variable, déclenché uniquement sur `EACCES` ou contention persistante, avec `udevadm trigger` ciblé `tty`/`usb`. |
| **Flash `app-only` sur carte vierge** | Carte non bootable (pas de bootloader/NVS) | Détection `read_flash` sur `0x8000`/`0x9000` bloquant le mode `update` sur une carte vierge. |

## Non-Functional Requirements

*   **Durée & réactivité** : provisionnement complet (téléchargement exclu) `< 45 s` ; boucle GTK4 jamais bloquée pendant `esptool` / `nmcli` / HTTPS (threads dédiés + `GLib.idle_add`).
*   **Sécurité** : zéro mot de passe par défaut en release ; mots de passe WPA2 générés par `secrets` (entropie ≥ 95 bits) jamais écrits dans les logs ni dans la base locale SQLite `equine.db` (stockés uniquement dans la NVS flashée et le trousseau NetworkManager ; le fichier temporaire patché est créé en `0600` dans `$XDG_RUNTIME_DIR` et supprimé dans `finally`) ; téléchargements limités à la liste blanche HTTPS GitHub (`github.com`, `api.github.com`, `objects.githubusercontent.com`, `release-assets.githubusercontent.com`).
*   **Rétrocompatibilité** : `src/esp32_udp_source.py` reste compatible avec les datagrammes de 19 octets existants tout en ignorant les accusés `b"WTOK"` ; les builds développeur locaux avec `secrets.h` continuent de compiler sans changement.

## Alternatives Considered

### Alternative A : Provisionnement Wi-Fi post-flash par protocole série USB (`Serial`)

*   **Pros** : Ne nécessite pas de générer de partition binaire NVS côté PC ; utilise directement `Preferences.putString()` dans le firmware.
*   **Cons** : Échoue silencieusement sur les cartes dont le routage USB-CDC natif (`ARDUINO_USB_CDC_ON_BOOT`) diffère du pont UART0 ; impose un parseur série C++ multiplexé avec les logs `Serial.printf` et un délai fragile de ré-énumération USB après reboot.
*   **Reason for Rejection** : Rejected by author: la génération hôte de la partition NVS v2 (20 Ko) via `esp-idf-nvs-partition-gen` patchée à `0x9000` dans la passe `esptool` s'effectue en une seule opération d'écriture, indépendamment du routage série, et ne nécessite aucun protocole série dans le firmware.

### Alternative B : Générateur binaire NVS v2 codé à la main au lieu de `esp-idf-nvs-partition-gen`

*   **Pros** : Évite une dépendance PyPI supplémentaire.
*   **Cons** : Risque élevé d'incompatibilité silencieuse (CRC32 inversé `esp_rom_crc32_le`, bitmap 2 bits, spans multi-entrées) qui ferait rejeter la partition par `nvs_flash_init()`.
*   **Reason for Rejection** : Rejected by author: réutiliser le paquet officiel Apache-2.0 pur Python `esp-idf-nvs-partition-gen` garantit la conformité ESP-IDF avec ~30 lignes de wrapper.

### Alternative C : Flash depuis un navigateur Web via ESP Web Tools (WebSerial)

*   **Pros** : Zéro dépendance `esptool` dans l'application Python.
*   **Cons** : Impose un navigateur basé sur Chromium (absent par défaut sur certaines configurations GNOME/Firefox), ne résout pas `udev`/`ModemManager`, et ne peut ni créer le profil NetworkManager (`ipv4.never-default yes`) ni exécuter la sonde UDP `WTHB` → `WTOK`.
*   **Reason for Rejection** : Rejected by author: l'utilisateur souhaite une expérience intégrée sans ligne de commande dans `wt9011dcl-gnome` avec un mode CLI partageant le même cœur Python.

### Alternative D : Import direct des API internes Python d'`esptool`

*   **Pros** : Évite de lancer un sous-processus Python.
*   **Cons** : Les API internes d'`esptool` ont cassé entre v4 et v5, l'annulation d'un flash en cours est complexe dans un thread Python, et le GIL peut ralentir la boucle GTK4.
*   **Reason for Rejection** : Rejected by author: invoquer `sys.executable -m esptool` en sous-processus isole l'API, permet la lecture directe de la progression `(XX %)` sur stdout et l'annulation par `SIGTERM`.

### Alternative E : 9e onglet permanent dans `Adw.ViewStack` au lieu d'une fenêtre modale

*   **Pros** : Accessible en un clic depuis la barre d'onglets principale.
*   **Cons** : `MainWindow` compte déjà 8 onglets dans `Adw.ViewStack` ; ajouter un 9e onglet pour un flux de configuration ponctuel encombre la `HeaderBar`.
*   **Reason for Rejection** : Rejected by author: une fenêtre modale `Adw.Window` lancée depuis le menu principal, `CoachView` et `HelpView` préserve la clarté de la navigation principale.

### Alternative F : Contrôle NetworkManager via `Gio.DBus` (`org.freedesktop.NetworkManager`)

*   **Pros** : Aucune dépendance à l'exécutable `nmcli`.
*   **Cons** : Plus verbeux à implémenter et introduit une dépendance `Gio`/GLib dans le CLI autonome.
*   **Reason for Rejection** : Rejected by author: `nmcli` en sous-processus (liste d'arguments fixe, zéro shell) fonctionne identiquement en GUI et en CLI, se simule par mock de sous-processus en tests unitaires, et dispose d'un repli affichant SSID et mot de passe copiables si absent.

--------------------------------------------------------------------------------

## Additional Resources

*   Brief d'idéation initial : [`concepts_brief.md`](../../concepts_brief.md)
*   Document de conception du Mode Coach : [`equine-locomotion-monitoring.md`](./equine-locomotion-monitoring.md)
*   Code source de référence : [`firmware/esp32_relay/src/main.cpp`](../../firmware/esp32_relay/src/main.cpp), [`firmware/esp32_relay/platformio.ini`](../../firmware/esp32_relay/platformio.ini), [`src/esp32_udp_source.py`](../../src/esp32_udp_source.py), [`src/ui/window.py`](../../src/ui/window.py), [`src/ui/coach_view.py`](../../src/ui/coach_view.py)

## Future Improvements

*   **QR code Wi-Fi (via `segno` + Cairo)** : afficher un QR code scannable (`WIFI:T:WPA;S:...;P:...;;`) en fin d'assistant pour connecter rapidement un second PC ou appareil.
*   **Appairage BLE par adresse MAC fixe (`ble_mac`)** : exploiter une clé NVS `ble_mac` pour lier un relais ESP32 à un capteur WT9011DCL spécifique dans un centre équestre accueillant plusieurs chevaux équipés simultanément.
*   **Mises à jour OTA sécurisées** : exploiter le second slot `app1` de `min_spiffs.csv` pour proposer des mises à jour firmware en Wi-Fi.
*   **Attestations cryptographiques GitHub** : compléter `SHA256SUMS.txt` par une vérification d'attestation de provenance (`gh attestation` / signature Ed25519).
*   **Paquet `.deb` natif Debian/Ubuntu** : embarquer `/etc/udev/rules.d/99-wt9011-esp32.rules` à l'installation du paquet.

--------------------------------------------------------------------------------

## Detailed Implementation Plan

L'implémentation est découpée en **4 phases incrémentales**, chacune laissant le dépôt compilable et testé. Les deux dépendances runtime Python ajoutées (`esptool` et `esp-idf-nvs-partition-gen`, versions épinglées à l'item 6) couvrent le flash et la génération NVS ; les requêtes HTTPS, la vérification SHA-256 et la génération de secrets restent en bibliothèque standard Python (`urllib.request`, `hashlib`, `secrets`).

### Phase 1 : Firmware ESP32 (NVS + `WTOK` + `min_spiffs.csv`) & Workflow GitHub Actions CI

#### 1. `firmware/esp32_relay/platformio.ini` (Modify)
*   **Type / Scope** : Configuration build PlatformIO (INI).
*   **Proposed Changes** : Épingler `platform = espressif32@6.9.0`, définir `board_build.flash_mode = dio` et `board_build.partitions = min_spiffs.csv` dans `[env]`, et ajouter `[env:esp32-s3-release]` (`extends = env:esp32-s3-devkitc-1`) et `[env:esp32-c3-release]` (`extends = env:esp32-c3-devkitm-1`) définissant `-DWT9011_RELEASE_BUILD=1` et `extra_scripts = post:scripts/merge_firmware.py`.

#### 2. `firmware/esp32_relay/scripts/merge_firmware.py` (Create)
*   **Type / Scope** : Script post-build PlatformIO (Python).
*   **Proposed Changes** :
    *   Mapper `BOARD_MCU` (`esp32s3` → `esp32-s3`, `esp32c3` → `esp32-c3`) et vérifier que `firmware.bin` reste `< 90 %` du slot `app0` (`0x1E0000`).
    *   Copier `firmware.bin` vers `firmware/esp32_relay/dist/esp32-<s3|c3>-app.bin`.
    *   Appeler `esptool --chip <mcu> merge_bin --flash_mode dio --flash_size 4MB -o firmware/esp32_relay/dist/esp32-<s3|c3>-merged.bin` en combinant `env["FLASH_EXTRA_IMAGES"]` (`0x0 bootloader.bin`, `0x8000 partitions.bin`, `0xe000 boot_app0.bin`) et `0x10000 firmware.bin`.

#### 3. `firmware/esp32_relay/src/main.cpp` (Modify)
*   **Type / Scope** : Firmware pont ESP32-S3/C3 (C++ / Arduino).
*   **Proposed Changes** :
    *   Encadrer le bloc `#if __has_include("secrets.h")` par `#ifndef WT9011_RELEASE_BUILD` afin qu'aucune valeur de `secrets.h.example` ne soit compilée dans les binaires release.
    *   Lire `ssid` et `pass` depuis `Preferences` (namespace `"wt9011"`, mode lecture seule).
    *   Sous `#ifdef WT9011_RELEASE_BUILD`, si `ssid` est vide ou `pass.length() < 8`, positionner `static bool g_unprovisioned = true;`, journaliser l'état non provisionné et retourner tôt de `setup()` avant `WiFi.softAP`/`udp.begin`/`NimBLEDevice::init`. En tête de `loop()`, ajouter `if (g_unprovisioned) { delay(1000); return; }`. En build dev local, conserver le repli `secrets.h`.
    *   Dans `poll_udp_heartbeat()`, répondre 4 octets `b"WTOK"` en unicast sur réception de `b"WTHB"`.

#### 4. `src/esp32_udp_source.py` et `tests/test_acquisition.py` (Modify)
*   **Type / Scope** : Récepteur UDP PC et test unitaire Phase 1 (Python).
*   **Proposed Changes** : Définir `HEARTBEAT_ACK_PAYLOAD = b"WTOK"`, ignorer `b"WTOK"` dans `parse_datagram()` (retourner `[]` sans incrémenter `malformed_count`), corriger la docstring erronée (`Header (20 bytes)` → `Header (19 bytes)`), et ajouter le test unitaire correspondant dans `tests/test_acquisition.py`.

#### 5. `.github/workflows/build-esp32-firmware.yml` (Create)
*   **Type / Scope** : Pipeline CI/CD GitHub Actions (YAML).
*   **Proposed Changes** : Déclenchement sur tag `firmware-v*` et `workflow_dispatch` avec `permissions: contents: write` ; installe PlatformIO, compile `esp32-s3-release` et `esp32-c3-release`, génère `SHA256SUMS.txt` sur les 4 `.bin`, publie les 5 fichiers en pièce jointe de la GitHub Release uniquement si `startsWith(github.ref, 'refs/tags/firmware-v')`, et les dépose en artefacts de workflow sur `workflow_dispatch`.
*   **Checkpoint Phase 1** : `python3 -m unittest tests/test_acquisition.py -v`

---

### Phase 2 : Cœur Python Partagé (`src/esp32_setup/`) & Outil CLI

#### 6. `pyproject.toml` (Modify)
*   **Type / Scope** : Configuration packaging Python (TOML).
*   **Proposed Changes** : Ajouter `esptool>=4.7,<5` et `esp-idf-nvs-partition-gen>=0.1.2` dans `[project].dependencies` (le CLI est invoqué via `python3 -m src.esp32_setup`).

#### 7. `resources/99-wt9011-esp32.rules` et `scripts/install_udev_rule.sh` (Create)
*   **Type / Scope** : Règle udev statique et script d'installation privilégié unique.
*   **Proposed Changes** :
    *   `resources/99-wt9011-esp32.rules` : pour chacun des 4 VIDs (`303a` Espressif, `10c4` CP210x, `1a86` CH340/CH9102, `0403` FTDI), déclarer deux règles : `SUBSYSTEM=="usb", ATTR{idVendor}=="<vid>", ENV{ID_MM_DEVICE_IGNORE}="1"` (suppression `ModemManager`) et `SUBSYSTEM=="tty", ATTRS{idVendor}=="<vid>", TAG+="uaccess"` (accès utilisateur).
    *   `scripts/install_udev_rule.sh` : script à chemin fixe sans paramètre résolvant `resources/99-wt9011-esp32.rules` relativement à `dirname "$0"`, copiant la règle dans `/etc/udev/rules.d/99-wt9011-esp32.rules` (`install -m 644`) puis exécutant `udevadm control --reload-rules` et `udevadm trigger --subsystem-match=tty --subsystem-match=usb`.

#### 8. `src/esp32_setup/__init__.py` et `src/esp32_setup/udev_helper.py` (Create)
*   **Type / Scope** : Détection ports série & permissions Linux (Python).
*   **Proposed Changes** : Implémenter `list_serial_ports()`, `diff_new_ports(before, after)`, `check_port_access(port)`, `is_udev_rule_installed()` et `install_udev_rule_via_pkexec()` invoquant `["pkexec", "/bin/sh", <chemin_absolu_install_udev_rule.sh>]` en un seul prompt Polkit.

#### 9. `src/esp32_setup/nvs_builder.py` (Create)
*   **Type / Scope** : Générateur NVS v2 (wrapper `esp-idf-nvs-partition-gen`) & détecteur d'état (Python).
*   **Proposed Changes** :
    *   `derive_ssid_from_mac(mac: str) -> str` : supprimer `:`/`-`, extraire les 4 derniers caractères hexadécimaux en majuscules → `WT9011-Relay-XXXX`.
    *   `generate_wpa2_password(length: int = 16) -> str` : `secrets.choice(string.ascii_letters + string.digits)` (62 caractères, ≈ 95,3 bits d'entropie).
    *   `build_nvs_partition(ssid: str, password: str, size: int = 0x5000) -> bytes` : wrapper autour de `esp_idf_nvs_partition_gen.nvs_partition_gen.generate` en version 2.
    *   `is_board_provisioned(part_header_32b: bytes, nvs_page0_4k: bytes) -> bool` : vérifier `part_header_32b[:2] == b"\xaa\x50"`, `len(nvs_page0_4k) == 4096`, état page `int.from_bytes(nvs_page0_4k[0:4], "little") in (0xFFFFFFFE, 0xFFFFFFFC)`, puis parcourir les 126 entrées de 32 octets à partir de l'octet 64 dont l'état 2-bits dans le bitmap `[32:64]` vaut `0b10` (written) avec `entry[0] == 0` (`ns_index=0`), `entry[1] == 0x01` (`U8`) et `entry[8:24] == b"wt9011" + b"\x00" * 10`.

#### 10. `src/esp32_setup/release_client.py` (Create)
*   **Type / Scope** : Client GitHub Releases & cache local (Python / `urllib` + `hashlib`).
*   **Proposed Changes** :
    *   Constante `DEFAULT_GITHUB_REPO = "smilebob/wt9011dcl-gnome"` (surchargeable par `WT9011_FIRMWARE_REPO`) et dataclass `ReleaseInfo(tag: str, assets: dict[str, str])`.
    *   `fetch_latest_firmware_release(cache_dir)` : requêter `https://api.github.com/repos/{repo}/releases`, sélectionner la première release non-draft et non-prerelease dont `tag_name.startswith("firmware-v")`, persister `<cache_dir>/releases_meta.json` (`{"etag": str, "release": dict}`) pour gérer HTTP `304 Not Modified`.
    *   `download_and_verify(chip, mode, cache_dir)` : mapper `(chip, mode)` vers `esp32-<s3|c3>-merged.bin` (`setup`) ou `esp32-<s3|c3>-app.bin` (`update`), utiliser un gestionnaire de redirection (`HTTPRedirectHandler`) limité à la liste blanche HTTPS (`github.com`, `api.github.com`, `objects.githubusercontent.com`, `release-assets.githubusercontent.com`), parser `SHA256SUMS.txt` (`<64-hex>  <filename>`) et vérifier le SHA-256 avant renommage atomique dans `$XDG_CACHE_HOME/wt9011dcl-gnome/firmware/<tag>/`.
    *   `find_cached_firmware(chip, mode, cache_dir)` : repli hors-ligne ou HTTP 403.

#### 11. `src/esp32_setup/flasher.py` (Create)
*   **Type / Scope** : Wrapper sous-processus `esptool` (Python / `subprocess`).
*   **Proposed Changes** :
    *   Définir la taxonomie d'exceptions partagée : `PermissionDeniedError`, `PortBusyError`, `BootloaderSyncError`, `UnsupportedChipError`, `UnprovisionedBoardError`, `FlashCancelledError`.
    *   `detect_chip(port) -> ChipInfo(chip, mac, is_provisioned)` : `chip` canonique `"esp32-s3"` ou `"esp32-c3"` (sinon `UnsupportedChipError`), backoff jusqu'à 15 s sur `/dev/ttyACM*` en cas de contention `ModemManager`, `read_flash` de 32 octets à `0x8000` et 4096 octets à `0x9000`.
    *   `patch_nvs_into_merged(merged_bin: bytes, nvs_bin: bytes, offset: int = 0x9000) -> bytes`.
    *   `ESP32Flasher.flash(port: str, chip: str, bin_path: Optional[Path], mode: Literal["setup", "update", "nvs-only"], nvs_bytes: Optional[bytes] = None, on_progress: Optional[Callable[[int, str], None]] = None, force: bool = False)` : conversion `chip.replace("-", "")` pour `--chip`, drapeaux `--flash_mode dio --flash_size 4MB`, mode `setup` (`0x0`, binaire fusionné patché), mode `update` (`0x10000`, `app.bin`, lève `UnprovisionedBoardError` sur carte vierge sauf `force=True`), mode `nvs-only` (`0x9000`, `bin_path=None`), fichier temporaire créé par `os.open(..., os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)` dans `$XDG_RUNTIME_DIR` (repli `tempfile.gettempdir()`) nettoyé en `finally`, parsing de progression `(XX %)`, `cancel()` par `SIGTERM`.

#### 12. `src/esp32_setup/wifi_provisioner.py` (Create)
*   **Type / Scope** : Provisionnement NetworkManager & sonde UDP (Python).
*   **Proposed Changes** :
    *   `wait_for_ssid(ssid: str, timeout_s: float = 15.0) -> bool` : `nmcli device wifi rescan` + polling.
    *   `configure_nmcli_softap(ssid: str, password: str, connect: bool = True)` : lever `NmcliNotFoundError` si `shutil.which("nmcli")` est `None` ; tester `nmcli con show <ssid>` pour exécuter `nmcli con modify` (si existant) ou `nmcli con add type wifi ifname "*" con-name <ssid> ssid <ssid> wifi-sec.key-mgmt wpa-psk wifi-sec.psk <password> ipv4.never-default yes connection.autoconnect no`, puis `nmcli con up <ssid>` si `connect=True` (arguments en liste sans shell).
    *   `connect_existing_softap(ssid: str) -> bool` : vérifier `nmcli con show <ssid>` puis exécuter `nmcli con up <ssid>` sans modifier le profil (utilisé en mode `update`).
    *   `probe_relay_udp(host: str = "192.168.4.1", port: int = 5555, attempts: int = 5, timeout_s: float = 1.0) -> bool` : socket UDP sur port local éphémère (sans `bind` sur `5555`) réutilisant `HEARTBEAT_PAYLOAD` et `HEARTBEAT_ACK_PAYLOAD` depuis `src/esp32_udp_source.py`.

#### 13. `src/esp32_setup/__main__.py` (Create)
*   **Type / Scope** : Interface CLI avancée (Python / `argparse`).
*   **Proposed Changes** : Exposer `python3 -m src.esp32_setup` avec `--mode auto|setup|update|nvs-only`, `--port`, `--bin`, `--no-wifi`, `--probe-only`, `--install-udev`, `--force`. En mode `update`, utiliser `connect_existing_softap(derive_ssid_from_mac(chip_info.mac))` sans recréer le profil ni afficher de mot de passe.

#### 14. `tests/test_esp32_setup.py` (Create)
*   **Type / Scope** : Suite de tests unitaires Phase 2 (`unittest`).
*   **Proposed Changes** :
    *   `nvs_builder` : génération NVS v2, entropie mot de passe, `derive_ssid_from_mac`, `is_board_provisioned` (vrai, faux, entrée effacée).
    *   `release_client` : liste blanche HTTPS, filtrage `firmware-v*`, cache `ETag`/304, vérification/rejet SHA-256, repli cache sur HTTP 403.
    *   `flasher` : `patch_nvs_into_merged`, nettoyage fichier `0600`, `esptool` mocké (`chip_id`, `read_mac`, backoff `ModemManager`, progression, `SIGTERM`, refus `update` sur carte vierge sans `--force`).
    *   `udev_helper` et `wifi_provisioner` : diff ports, 1 appel `pkexec`, `nmcli` rescan + profil idempotent + `connect_existing_softap`, sonde UDP localhost `WTHB`→`WTOK`.
*   **Checkpoint Phase 2** : `python3 -m compileall -q main.py src tests && python3 -m unittest discover -s tests -p "test_*.py" -v`

---

### Phase 3 : Assistant Modal GTK4 (`src/ui/esp32_wizard.py`) & Intégration UI

#### 15. `src/ui/esp32_wizard.py` (Create)
*   **Type / Scope** : Assistant graphique modal 5 étapes (Python / GTK4 / Libadwaita).
*   **Proposed Changes** : Implémenter `ESP32SetupWizard(Adw.Window)` (`__init__(self, transient_for: Optional[Gtk.Window] = None)`) en français avec `Gtk.Stack` linéaire, gestionnaire `close-request` appelant `flasher.cancel()` et garde `_closed` dans les callbacks `GLib.idle_add` :
    1. Branchement USB (diff ports + diagnostic câble charge-only / port USB-C S3 + bouton `pkexec` si `EACCES` ou contention persistante).
    2. Détection auto puce S3/C3 et état vierge vs configuré (sélection auto `setup` ou `update`, action secondaire « Réinitialiser le Wi-Fi ») + téléchargement GitHub / cache / `.bin` local.
    3. Progression flash `esptool` + bouton Annuler + aide visuelle `BOOT`+`RST`.
    4. Connexion Wi-Fi après `wait_for_ssid(ssid)` (avec aide `RST`/rebranchement si le SoftAP n'apparaît pas) :
       * En mode `setup` ou `nvs-only` : appel `configure_nmcli_softap(ssid, password)` + affichage du SSID et du mot de passe copiables.
       * En mode `update` : appel `connect_existing_softap(ssid)` sans modifier le profil, masquage de la copie du mot de passe (mention « mot de passe Wi-Fi existant conservé »), et message de repli pour connexion manuelle si le profil n'existe pas sur l'hôte.
    5. Sonde UDP `WTHB`→`WTOK` affichant « Relais prêt ! ».

#### 16. `src/ui/window.py`, `src/ui/coach_view.py`, `src/ui/help_view.py`, `main.py` (Modify)
*   **Type / Scope** : Points d'entrée UI vers l'assistant (Python / GTK4).
*   **Proposed Changes** : Enregistrer `Gio.SimpleAction.new("open_esp32_wizard", None)` dans `main.py` (ré-affichant l'instance existante si déjà ouverte), ajouter l'entrée de menu dans `calib_section` de `window.py`, lier un bouton dans `CoachView` (affiché quand `esp32_udp` est sélectionné) et un groupe dédié dans `HelpView` (bouton assistant + référence vers `docs/USER_GUIDE.md`) via `set_action_name("app.open_esp32_wizard")`.
*   **Checkpoint Phase 3** : `python3 -m compileall -q main.py src tests && python3 -c "import src.ui.esp32_wizard, src.ui.window" && python3 -m unittest discover -s tests -p "test_*.py" -v`

---

### Phase 4 : Mode d'Emploi Illustré & Documentation Développeur

#### 17. `docs/USER_GUIDE.md` et `DEVELOPER_GUIDE.md` (Modify)
*   **Type / Scope** : Documentation utilisateur et développeur (Markdown).
*   **Proposed Changes** :
    *   `docs/USER_GUIDE.md` : remplacer la section PlatformIO par un pas-à-pas illustré (schémas Mermaid/ASCII intégrés, aucun fichier image externe) « Configurer un ESP32 neuf sans terminal » (checklist câble/port S3/C3, étapes de l'assistant, dépannage visuel), avec encart séparé pour le mode CLI avancé.
    *   `DEVELOPER_GUIDE.md` : documenter `src/esp32_setup/`, `esp-idf-nvs-partition-gen`, le patch `0x9000`, `min_spiffs.csv`, la règle `udev` (`ModemManager`) et la CI GitHub Actions `firmware-v*`.
*   **Checkpoint Phase 4** : `python3 -m unittest discover -s tests -p "test_*.py" -v`.

### Verification Plan

*   **Compilation et build** : `python3 -m compileall -q main.py src tests` + import GTK4 `src.ui.esp32_wizard` + compilation CI PlatformIO (`esp32-s3-release` et `esp32-c3-release`, taille `< 90 %` de `app0`).
*   **Tests unitaires** : `python3 -m unittest discover -s tests -p "test_*.py" -v` (couvrant `nvs_builder`, `release_client`, `flasher`, `udev_helper`, `wifi_provisioner`, `WTOK` dans `ESP32UDPSource`).
*   **Analyse statique** : `ruff check src/ tests/ main.py` (code de retour `0`).
*   **Couverture de tests** : `>= 80 %` sur `src/esp32_setup/` (`pytest --cov=src/esp32_setup --cov-report=term-missing --cov-fail-under=80 tests/test_esp32_setup.py`).
*   **Validation matérielle** : test sur un ESP32-S3 ou ESP32-C3 vierge sur Debian/GNOME sans règle `udev` préalable, vérifiant CUJ 1 (brancher → `pkexec` unique → flash + NVS → rescan `nmcli` → `WTOK` → télémétrie WT9011DCL) et CUJ 3 (mise à jour `app-only` auto-détectée préservant le SSID/mot de passe).

--------------------------------------------------------------------------------

*Drafted & Revised with EGM*
