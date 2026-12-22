# Provisionnement Clé-en-Main d'un ESP32-S3 / ESP32-C3 Vierge dans `wt9011dcl-gnome`

*   **Author:** smilebob
*   **Status:** Draft
*   **Date:** 2026-12-22

--------------------------------------------------------------------------------

## Overview

Ce document décrit l'ajout d'un flux complet de provisionnement matériel permettant à un utilisateur non-technicien (coach équestre) de transformer un **ESP32-S3 ou ESP32-C3 neuf sorti de sa boîte** en relais Wi-Fi opérationnel pour `wt9011dcl-gnome`, **sans aucune ligne de commande**. L'opération s'effectue depuis un assistant graphique modal intégré à l'application GTK4/Libadwaita, doublé d'un outil CLI partageant le même cœur Python (`src/esp32_setup/`) pour les utilisateurs avancés. Les firmwares précompilés (S3 + C3, images complètes et app-only) sont produits par GitHub Actions et téléchargés depuis GitHub Releases avec vérification SHA-256 et cache local hors-ligne.

## The Problem

Aujourd'hui, utiliser le relais ESP32 (`firmware/esp32_relay/`) sur une carte neuve impose une chaîne d'étapes réservées à un développeur embarqué :

1. **Compilation C++ locale obligatoire** : aucun binaire `.bin` précompilé n'est publié ; l'utilisateur doit installer PlatformIO, créer un fichier `secrets.h` et compiler le firmware en ligne de commande.
2. **Identifiants Wi-Fi figés à la compilation** : `main.cpp` lit `WIFI_AP_SSID` et `WIFI_AP_PASS` dans `secrets.h` (ou retombe sur un mot de passe par défaut `CHANGE_ME_WPA2_PASS`). Un binaire générique précompilé ne permet pas d'attribuer un mot de passe unique par carte, et un SSID identique (`WT9011-Relay`) provoque des collisions entre deux coachs dans le même centre équestre.
3. **Frictions système Linux non gérées** : sur un poste GNOME standard, `/dev/ttyACM0` et `/dev/ttyUSB0` renvoient `PermissionError` (`dialout`), `ModemManager` capture les périphériques Espressif natifs pendant 5 à 15 s au branchement, et NetworkManager coupe les points d'accès sans Internet faute de `ipv4.never-default yes`.
4. **Pièges matériels sans diagnostic** : un câble USB-C « charge uniquement », le mauvais port sur un ESP32-S3 double-port ou un échec d'auto-reset bootloader laissent l'utilisateur bloqué sans message exploitable. De plus, l'ESP32 reste muet sur UDP tant qu'aucun capteur WT9011DCL n'est allumé, empêchant de tester le relais sur le bureau.

La solution proposée supprime toute compilation côté utilisateur, génère sur le PC hôte une partition NVS unique (`WT9011-Relay-XXXX` + mot de passe WPA2 aléatoire) flashée atomiquement dans la même passe `esptool`, automatise les permissions `udev` (`pkexec` uniquement si nécessaire) et le profil NetworkManager (`nmcli`), et valide la liaison par un accusé UDP `WTHB` → `WTOK`.

## Goals

*   **Zéro ligne de commande pour l'utilisateur lambda** : assistant modal GTK4/Libadwaita guidant de bout en bout (branchement USB + détection câble/port, permissions `udev`, détection automatique puce S3/C3, téléchargement + SHA-256 + cache local, flash + NVS unique, configuration Wi-Fi NetworkManager + QR code, test UDP `WTHB` → `WTOK`).
*   **Outil CLI partageant le même cœur** : `python3 -m src.esp32_setup` exposant les mêmes étapes (détection, téléchargement, flash initial, mise à jour app-only, re-provisionnement NVS, test UDP) pour les utilisateurs avancés et le débogage.
*   **Build CI reproductible sur GitHub Actions** : compilation automatique sur tag `firmware-vX.Y.Z` (et déclenchement manuel) avec `espressif32` épinglé, mode flash `dio` et table de partitions 4 Mo compatible clones, publiant sur GitHub Releases (`smilebob/wt9011dcl-gnome`) les binaires `merged` (`0x0`) et `app-only` (`0x10000`) pour ESP32-S3 et ESP32-C3 + `SHA256SUMS.txt`.
*   **Provisionnement NVS atomique sans protocole série C++** : génération côté PC de la partition binaire NVS (`0x9000`, 20 Ko) à partir de la MAC eFuse lue par `esptool`, flashée dans la même commande `esptool`, tout en préservant les identifiants lors d'une mise à jour firmware (`app-only` à `0x10000`).
*   **Sécurité par défaut** : suppression de tout mot de passe SoftAP par défaut dans les builds release (l'ESP32 reste en attente sans ouvrir de SoftAP si la NVS est vide) ; règle `udev` statique incluant `TAG+="uaccess"` et `ENV{ID_MM_DEVICE_IGNORE}="1"`.
*   **Mode d'emploi illustré accessible** : guide pas-à-pas simple (choix câble/port USB, captures/schémas, voyant, connexion Wi-Fi) intégré dans `docs/USER_GUIDE.md` et lié depuis `HelpView`.

## Non-Goals

*   **Mises à jour OTA en Wi-Fi** : le flash et la mise à jour se font uniquement par câble USB en v1.
*   **Appairage BLE par adresse MAC fixe du capteur WT9011DCL** : hors périmètre v1 (la clé NVS `ble_mac` est simplement réservée dans le schéma NVS pour v2).
*   **Support Windows, macOS ou sandbox Flatpak** : la v1 cible Linux GNOME natif (`udev` + NetworkManager).
*   **Gestion de LED RGB spécifique par carte tierce** : non requis en v1 (brochage trop hétérogène entre clones).
*   **Mode Wi-Fi client (STA) ou sous-réseau IP personnalisé** : le relais reste en SoftAP `192.168.4.1` UDP `5555` unidirectionnel (hormis l'ACK `WTOK` de 4 octets).

## Open Questions

*   **Question 1 (Politique de re-flash sur carte déjà configurée)** : Lorsqu'un utilisateur relance l'assistant sur un ESP32 déjà configuré, préfères-tu proposer explicitement deux modes (« Première installation / Nouveau mot de passe » vs « Mettre à jour le firmware sans changer le Wi-Fi ») ou toujours conserver l'option de mise à jour par défaut dès qu'une carte est reconnue ?

## Critical User Journeys (CUJs)

### CUJ 1 : Premier provisionnement d'un ESP32-S3 neuf sorti de sa boîte (zéro terminal)

*   **Given** : Un coach possède un PC Linux GNOME connecté à Internet et un ESP32-S3 neuf avec un câble USB-C données ; aucune règle `udev` n'est encore installée.
*   **When** : Le coach ouvre `wt9011dcl-gnome`, clique sur **Configurer un relais ESP32** (depuis le menu `☰` ou `CoachView`), branche l'ESP32 lorsque l'assistant le demande, accepte la fenêtre graphique de mot de passe système (`pkexec`) pour autoriser le port USB, puis clique sur **Installer le relais**.
*   **Then** : L'assistant détecte automatiquement l'ESP32-S3 et sa MAC eFuse, télécharge et vérifie (SHA-256) `esp32-s3-merged.bin` depuis GitHub Releases (et le met en cache local), génère la partition NVS (`WT9011-Relay-XXXX` + mot de passe WPA2 aléatoire), flashe firmware + NVS en une seule passe `esptool`, crée le profil Wi-Fi NetworkManager (`ipv4.never-default yes`), affiche le QR code / mot de passe, se connecte au SoftAP et confirme **« Relais prêt ! »** via l'ACK UDP `WTHB` → `WTOK`.

### CUJ 2 : Diagnostic d'un câble USB-C « charge uniquement » ou mauvais port

*   **Given** : Le coach branche son ESP32 avec un câble USB-C sans fils de données (la LED d'alimentation s'allume mais aucun `/dev/ttyACM*` ou `/dev/ttyUSB*` n'apparaît).
*   **When** : L'assistant surveille l'apparition d'un nouveau port série pendant 5 secondes après l'étape « Branchez votre ESP32 ».
*   **Then** : L'assistant affiche un diagnostic clair expliquant de tester un câble USB-C *données* ou l'autre port USB-C (sur ESP32-S3 double-port), avec un bouton **Réessayer** et une aide visuelle `BOOT` + `RST` en cas d'échec de synchronisation `esptool`.

### CUJ 3 : Mise à jour firmware hors-ligne ou en ligne de commande (utilisateur avancé)

*   **Given** : Un utilisateur avancé (ou un coach déjà équipé) veut mettre à jour le firmware sans perdre son réseau `WT9011-Relay-XXXX`, ou flasher hors-ligne depuis un `.bin` local en cache.
*   **When** : Il choisit « Mise à jour firmware (conserver le Wi-Fi) » dans l'assistant (ou exécute `python3 -m src.esp32_setup --mode update --bin ~/.cache/.../esp32-s3-app.bin`).
*   **Then** : Seule l'image `app-only` est flashée à `0x10000` (la partition NVS `0x9000` reste intacte), l'ESP32 redémarre avec le même SSID et le même mot de passe WPA2, et le profil NetworkManager existant continue de fonctionner sans reconfiguration.

## Technical Plan (Architecture)

### 1. Vue d'ensemble et flux de bout en bout

L'architecture repose sur un **cœur Python sans dépendance GTK (`src/esp32_setup/`)** consommé à la fois par l'assistant modal GTK4 (`src/ui/esp32_wizard.py`) et par le point d'entrée CLI (`python3 -m src.esp32_setup`). Le provisionnement Wi-Fi est fusionné dans la passe `esptool` en patchant la partition NVS (20 Ko à l'offset `0x9000`) avant écriture, ce qui supprime tout protocole série C++ et toute dépendance USB-CDC/UART0.

```text
[GitHub Actions CI (tag firmware-vX.Y.Z)]
  |-- PlatformIO (espressif32@6.9.0, DIO, 4MB default.csv)
  v
[GitHub Releases: smilebob/wt9011dcl-gnome]
  |-- esp32-s3-merged.bin, esp32-s3-app.bin
  |-- esp32-c3-merged.bin, esp32-c3-app.bin
  |-- SHA256SUMS.txt
  v (HTTPS + vérif SHA-256 -> cache $XDG_CACHE_HOME/wt9011dcl-gnome/firmware/)
[src/esp32_setup/ (Cœur partagé GUI + CLI)]
  |-- udev_helper.py      : diff ports /dev/tty{ACM,USB}*, règle udev (uaccess + ID_MM_DEVICE_IGNORE)
  |-- release_client.py   : fetch GitHub Releases, vérif SHA-256, cache local & .bin hors-ligne
  |-- nvs_builder.py      : générateur pur Python de partition NVS v2 (20 Ko, namespace "wt9011")
  |-- flasher.py          : sous-processus esptool (détection S3/C3 + MAC eFuse, patch 0x9000, flash)
  |-- wifi_provisioner.py : profil NetworkManager (nmcli, ipv4.never-default yes) + sonde WTHB->WTOK
  v
[ESP32-S3 / ESP32-C3 (firmware/esp32_relay/src/main.cpp)]
  |-- Lit Preferences("wt9011"): ssid, pass (refuse SoftAP si vide en build release)
  |-- Répond "WTOK" (4B) sur réception de "WTHB" (UDP 5555) pour validation sans capteur cheval
```

### 2. Build CI Reproductible & Format des Releases (`.github/workflows/build-esp32-firmware.yml`)

*   Déclenchement sur push de tag `firmware-v*` et `workflow_dispatch`.
*   `firmware/esp32_relay/platformio.ini` épingle `platform = espressif32@6.9.0`, impose `board_build.flash_mode = dio`, `board_build.partitions = default.csv` (table 4 Mo standard : bootloader `0x0`, table partitions `0x8000`, **NVS `0x9000` taille `0x5000` = 20 Ko**, `otadata` `0xe000`, **app0 `0x10000`**), et ajoute `-DWT9011_RELEASE_BUILD=1` sur les builds CI.
*   Un script post-build (`firmware/esp32_relay/scripts/merge_firmware.py`) appelle `esptool merge_bin` pour produire pour chaque cible (`esp32-s3`, `esp32-c3`) :
    *   `esp32-<chip>-merged.bin` (image complète démarrant à `0x0`, pour première installation),
    *   `esp32-<chip>-app.bin` (binaire applicatif seul, flashé à `0x10000` lors des mises à jour sans toucher à la NVS `0x9000`).
*   Le workflow calcule `SHA256SUMS.txt` sur les 4 binaires et publie la GitHub Release.

### 3. Firmware ESP32 : Lecture NVS & Accusé UDP (`firmware/esp32_relay/src/main.cpp`)

*   Au `setup()`, ouvre `Preferences prefs; prefs.begin("wt9011", true);` et lit les clés `ssid` et `pass`.
*   **Sécurité vierge** : si `WT9011_RELEASE_BUILD` est défini et que `ssid` ou `pass` est vide (ou `pass.length() < 8`), l'ESP32 **n'ouvre pas de SoftAP**, journalise `[WiFi] Unprovisioned: flash NVS partition` et reste en attente. En build dev local (sans `WT9011_RELEASE_BUILD`), le repli `secrets.h` reste disponible pour les développeurs.
*   **Validation bout-en-bout (`WTHB` → `WTOK`)** : dans `poll_udp_heartbeat()`, à chaque réception de `b"WTHB"` sur UDP `5555`, l'ESP32 enregistre `peer_ip`/`peer_port` et renvoie immédiatement 4 octets `b"WTOK"` en unicast vers ce pair. `src/esp32_udp_source.py` ignore proprement les datagrammes `b"WTOK"` (sans incrémenter `malformed_count`).

### 4. Génération NVS sur l'Hôte & Flash Atomique (`src/esp32_setup/`)

*   **Détection câble et permissions (`udev_helper.py`)** :
    *   Compare la liste de `/dev/ttyACM*` et `/dev/ttyUSB*` avant et après branchement ; si aucun port n'apparaît sous 5 s, remonte un diagnostic structuré (« câble charge-only ou mauvais port USB-C »).
    *   Teste `os.access(port, os.R_OK | os.W_OK)`. Uniquement en cas d'échec (`EACCES`), propose d'installer la règle statique `/etc/udev/rules.d/99-wt9011-esp32.rules` contenant `TAG+="uaccess"` et `ENV{ID_MM_DEVICE_IGNORE}="1"` pour les VID `303a` (Espressif), `10c4` (CP210x), `1a86` (CH340/CH9102) et `0403` (FTDI) via `pkexec` avec arguments fixes (copie depuis un fichier statique du projet, jamais `pkexec sh -c` avec variables), suivi de `udevadm control --reload-rules` et `udevadm trigger`.
*   **Générateur NVS v2 pur Python (`nvs_builder.py`)** :
    *   Génère une partition binaire ESP-IDF NVS v2 de 20 Ko (`0x5000` octets = 5 pages de 4096 octets, page 0 active + pages 1..4 vierges `0xFF`), avec en-tête de page, CRC32 IEEE conforme ESP-IDF, bitmap d'états, entrée namespace `"wt9011"` (index 1) et entrées chaînes nul-terminées `"ssid"` (`WT9011-Relay-XXXX`, `XXXX` = 4 derniers hex de la MAC eFuse) et `"pass"` (16 caractères alphanumériques générés via `secrets.choice`).
*   **Flash via sous-processus `esptool` (`flasher.py`)** :
    *   Invoque `sys.executable -m esptool` (dépendance épinglée `esptool>=4.7,<5` dans `pyproject.toml`, annulable par `SIGTERM`).
    *   Étape 1 : `chip_id` + `read_mac` → identifie `esp32-s3` ou `esp32-c3` et lit la MAC eFuse.
    *   Étape 2 (Première installation) : copie `esp32-<chip>-merged.bin` dans un fichier temporaire, écrit les 20 Ko de la partition NVS à l'offset exact `0x9000` (évitant toute erreur `Overlapping images` d'`esptool`), puis exécute `write_flash --flash_mode dio --flash_size 4MB 0x0 <temp_patched.bin>` en lisant la progression `(XX %)` sur stdout.
    *   Étape 2 (Mise à jour) : exécute `write_flash --flash_mode dio --flash_size 4MB 0x10000 <app.bin>` sans toucher à `0x9000`.
*   **Provisionnement Wi-Fi & Sonde UDP (`wifi_provisioner.py`)** :
    *   Appelle `nmcli` (sans shell, liste d'arguments fixe) pour créer/mettre à jour le profil `<ssid>` avec `wifi-sec.key-mgmt wpa-psk`, `ipv4.never-default yes`, `connection.autoconnect no`, puis `nmcli con up <ssid>`. Si `nmcli` est absent, bascule proprement sur l'affichage SSID + mot de passe + chaîne QR (`WIFI:T:WPA;S:<ssid>;P:<pass>;;`).
    *   Envoie `b"WTHB"` sur `192.168.4.1:5555` (jusqu'à 5 tentatives / 5 s) et attend `b"WTOK"` pour valider **« Relais prêt ! »**.

### 5. Assistant Modal GTK4 (`src/ui/esp32_wizard.py`) & CLI (`src/esp32_setup/__main__.py`)

*   **Assistant GTK4 (`Adw.Window` modal)** en français, lancé depuis :
    1. Le menu principal `☰` (`app.open_esp32_wizard` → « Configurer un relais ESP32 »),
    2. Un bouton dédié dans `CoachView` affiché lorsque la source `Relais ESP32 (UDP 5555)` est sélectionnée,
    3. Un bouton dans `HelpView`.
*   Flux linéaire en 5 écrans (`Gtk.Stack`) : (1) Branchement USB & diagnostic câble/permissions, (2) Détection puce + choix Initial/Mise à jour + téléchargement/cache, (3) Progression flash + aide `BOOT`/`RST` + bouton Annuler, (4) Profil Wi-Fi + mot de passe copiable + QR code Cairo, (5) Test UDP `WTHB` → `WTOK` (« Relais prêt ! »).
*   **CLI (`python3 -m src.esp32_setup`)** : expose `--mode setup|update`, `--port`, `--bin`, `--no-wifi`, `--probe-only`, `--install-udev` en réutilisant les mêmes fonctions Python.

## Risks & Mitigations

| Risque / Mode de défaillance | Impact | Mitigation |
| :--- | :--- | :--- |
| **Capture `/dev/ttyACM*` par `ModemManager`** | Échec de synchronisation `esptool` pendant 5–15 s | Inclure `ENV{ID_MM_DEVICE_IGNORE}="1"` dans `99-wt9011-esp32.rules` + réessai automatique après `udevadm trigger`. |
| **Câble USB-C « charge uniquement » ou mauvais port S3** | Aucun port série détecté | Diff avant/après branchement dans l'écran 1 avec message visuel explicite + aide `BOOT`/`RST`. |
| **Coupure Internet pendant le setup (radio Wi-Fi unique)** | Impossible de télécharger le `.bin` après connexion au SoftAP | Ordre strict de l'assistant : téléchargement + SHA-256 **avant** toute bascule Wi-Fi, plus cache local XDG et sélection `.bin` hors-ligne. |
| **Corruption de téléchargement ou version incompatible** | Flash d'un binaire corrompu | Vérification SHA-256 obligatoire contre `SHA256SUMS.txt` via fichier temporaire atomique avant mise en cache ; vérification de correspondance puce (`S3` vs `C3`) avant `write_flash`. |
| **Élévation `pkexec` abusive ou injection shell** | Risque sécurité ou rejet utilisateur | Déclenchement uniquement sur `EACCES` réel, copie d'un fichier `.rules` statique (aucune interpolation shell), explication en français avant le prompt Polkit. |
| **Incompatibilité flash QIO / 8 Mo sur clones** | Boucle de reboot ESP32 après flash | `board_build.flash_mode = dio` et `default.csv` (4 Mo) épinglés dans `platformio.ini` et `--flash_mode dio --flash_size 4MB` passés à `esptool`. |

## Non-Functional Requirements

*   **Durée & réactivité** : provisionnement complet (téléchargement exclu) `< 45 s` ; boucle GTK4 jamais bloquée pendant `esptool` / `nmcli` / HTTPS (threads dédiés + `GLib.idle_add`).
*   **Sécurité** : zéro mot de passe par défaut en release ; mots de passe WPA2 générés par `secrets` (entropie ≥ 95 bits) jamais écrits en clair dans les logs ou dans `equine.db` (stockés uniquement dans la NVS flashée et le trousseau NetworkManager) ; téléchargements exclusivement en HTTPS vers `github.com/smilebob/wt9011dcl-gnome`.
*   **Rétrocompatibilité** : `src/esp32_udp_source.py` reste 100 % compatible avec les datagrammes 19 octets existants tout en ignorant proprement les accusés `b"WTOK"` ; les builds développeur locaux avec `secrets.h` continuent de compiler sans changement.

## Alternatives Considered

### Alternative A : Provisionnement Wi-Fi post-flash par protocole série USB (`Serial`)

*   **Pros** : Ne nécessite pas de générer de partition binaire NVS côté PC ; utilise directement `Preferences.putString()` dans le firmware.
*   **Cons** : Échoue silencieusement sur la moitié des cartes ESP32-S3/C3 selon le routage USB-CDC natif (`ARDUINO_USB_CDC_ON_BOOT`) vs pont UART0 ; impose un parseur série C++ multiplexé avec les logs `Serial.printf` et un délai fragile de ré-énumération USB après reboot.
*   **Reason for Rejection** : Rejected by author: la génération hôte de la partition NVS v2 (20 Ko) patchée à `0x9000` dans la passe `esptool` est atomique, indépendante du routage série, et ne nécessite aucun protocole série dans le firmware.

### Alternative B : Flash depuis un navigateur Web via ESP Web Tools (WebSerial)

*   **Pros** : Zéro dépendance `esptool` dans l'application Python.
*   **Cons** : Impose un navigateur basé sur Chromium (absent par défaut sur certaines configurations GNOME/Firefox), ne supprime pas le blocage Linux `udev`/`ModemManager`, et ne peut pas créer automatiquement le profil NetworkManager (`ipv4.never-default yes`) ni exécuter la sonde UDP `WTHB` → `WTOK`.
*   **Reason for Rejection** : Rejected by author: l'utilisateur souhaite une expérience intégrée sans ligne de commande dans `wt9011dcl-gnome` avec un mode CLI partageant le même cœur Python.

### Alternative C : Import direct des API internes Python d'`esptool`

*   **Pros** : Évite de lancer un sous-processus Python.
*   **Cons** : Les API internes d'`esptool` ont cassé entre v4 et v5, l'annulation propre d'un flash en cours est complexe dans un thread Python, et le verrou GIL peut ralentir la boucle GTK4.
*   **Reason for Rejection** : Rejected by author: invoquer `sys.executable -m esptool` en sous-processus isole l'API, permet la lecture directe de la progression `(XX %)` sur stdout et une annulation propre par `SIGTERM`.

### Alternative D : 9e onglet permanent dans `Adw.ViewStack` au lieu d'une fenêtre modale

*   **Pros** : Accessible en un clic depuis la barre d'onglets principale.
*   **Cons** : `MainWindow` compte déjà 8 onglets dans `Adw.ViewStack` ; ajouter un 9e onglet pour un flux de configuration ponctuel encombre la `HeaderBar`.
*   **Reason for Rejection** : Rejected by author: une fenêtre modale `Adw.Window` lancée depuis le menu principal, `CoachView` et `HelpView` préserve la clarté de la navigation principale.

### Alternative E : Contrôle NetworkManager via `Gio.DBus` (`org.freedesktop.NetworkManager`)

*   **Pros** : Aucune dépendance à l'exécutable `nmcli`.
*   **Cons** : Plus verbeux à implémenter et à tester en unitaire pour les profils WPA2 (`a{sa{sv}}`), et ne partage pas aussi simplement le même chemin de code avec le CLI autonome.
*   **Reason for Rejection** : Rejected by author: `nmcli` en sous-processus (liste d'arguments fixe, zéro shell) fonctionne identiquement en GUI et en CLI, se mocke trivialement en tests, et dispose d'un repli propre affichant SSID/mot de passe/QR code si absent.

--------------------------------------------------------------------------------

## Additional Resources

*   Brief d'idéation initial : [`concepts_brief.md`](../../concepts_brief.md)
*   Document de conception du Mode Coach : [`equine-locomotion-monitoring.md`](./equine-locomotion-monitoring.md)
*   Code source de référence : [`firmware/esp32_relay/src/main.cpp`](../../firmware/esp32_relay/src/main.cpp), [`firmware/esp32_relay/platformio.ini`](../../firmware/esp32_relay/platformio.ini), [`src/esp32_udp_source.py`](../../src/esp32_udp_source.py), [`src/ui/window.py`](../../src/ui/window.py), [`src/ui/coach_view.py`](../../src/ui/coach_view.py)

## Future Improvements

*   **Appairage BLE par adresse MAC fixe (`ble_mac`)** : exploiter la clé NVS `ble_mac` réservée pour lier un relais ESP32 à un capteur WT9011DCL spécifique dans un centre équestre accueillant plusieurs chevaux équipés simultanément.
*   **Mises à jour OTA sécurisées** : ajouter une mise à jour firmware en Wi-Fi sur le SoftAP une fois le parc de relais déployé.
*   **Attestations cryptographiques GitHub** : compléter `SHA256SUMS.txt` par une vérification d'attestation de provenance (`gh attestation` / signature Ed25519 embarquée dans l'application).
*   **Paquet `.deb` natif Debian/Ubuntu** : embarquer directement `/etc/udev/rules.d/99-wt9011-esp32.rules` à l'installation du paquet pour supprimer même la demande `pkexec` ponctuelle.

--------------------------------------------------------------------------------

## Detailed Implementation Plan

L'implémentation est découpée en **4 phases incrémentales**, chacune laissant le dépôt compilable et testé. Dépendance runtime Python ajoutée : `esptool>=4.7,<5` (invoqué en sous-processus) ; génération NVS v2 et requêtes HTTPS en bibliothèque standard Python (`struct`, `zlib`, `urllib.request`, `hashlib`, `secrets`).

### Phase 1 : Firmware ESP32 (NVS + `WTOK`) & Workflow GitHub Actions CI

#### 1. `firmware/esp32_relay/platformio.ini` (Modify)
*   **Type / Scope** : Configuration build PlatformIO (INI).
*   **Proposed Changes** : Épingler `platform = espressif32@6.9.0`, définir `board_build.flash_mode = dio`, `board_build.partitions = default.csv`, ajouter `extra_scripts = post:scripts/merge_firmware.py` et ajouter les environnements release (`esp32-s3-release`, `esp32-c3-release`) définissant `-DWT9011_RELEASE_BUILD=1`.

#### 2. `firmware/esp32_relay/scripts/merge_firmware.py` (Create)
*   **Type / Scope** : Script post-build PlatformIO (Python).
*   **Proposed Changes** : Appeler `esptool merge_bin` après compilation pour produire dans `dist/` les deux artefacts par cible (`esp32-<chip>-merged.bin` à `0x0` et `esp32-<chip>-app.bin` copié depuis `firmware.bin`).

#### 3. `firmware/esp32_relay/src/main.cpp` (Modify)
*   **Type / Scope** : Firmware pont ESP32-S3/C3 (C++ / Arduino).
*   **Proposed Changes** :
    *   Lire `ssid` et `pass` depuis `Preferences` (namespace `"wt9011"`, mode lecture seule).
    *   Sous `#ifdef WT9011_RELEASE_BUILD`, si `ssid` est vide ou `pass.length() < 8`, ne pas démarrer le SoftAP et journaliser l'état non provisionné. En build dev local, conserver le repli `secrets.h`.
    *   Dans `poll_udp_heartbeat()`, répondre immédiatement 4 octets `b"WTOK"` en unicast sur réception de `b"WTHB"`.

#### 4. `src/esp32_udp_source.py` (Modify)
*   **Type / Scope** : Récepteur UDP PC (Python).
*   **Proposed Changes** : Dans `parse_datagram()`, ignorer proprement les datagrammes `b"WTOK"` (retourner `[]` sans incrémenter `malformed_count`) et corriger la docstring (`Header (19 bytes)`).

#### 5. `.github/workflows/build-esp32-firmware.yml` (Create)
*   **Type / Scope** : Pipeline CI/CD GitHub Actions (YAML).
*   **Proposed Changes** : Déclenchement sur tag `firmware-v*` et `workflow_dispatch` ; installe PlatformIO, compile `esp32-s3-release` et `esp32-c3-release`, génère `SHA256SUMS.txt` sur les 4 `.bin`, et publie les 5 fichiers en pièce jointe de la GitHub Release.
*   **Checkpoint Phase 1** : `python3 -m unittest tests/test_acquisition.py -v` (+ validation YAML workflow).

---

### Phase 2 : Cœur Python Partagé (`src/esp32_setup/`) & Outil CLI

#### 6. `pyproject.toml` (Modify)
*   **Type / Scope** : Configuration packaging Python (TOML).
*   **Proposed Changes** : Ajouter `esptool>=4.7,<5` aux dépendances (ou extra `esp32`) et déclarer l'entrée CLI `wt9011-esp32-setup = "src.esp32_setup.__main__:main"`.

#### 7. `resources/99-wt9011-esp32.rules` (Create)
*   **Type / Scope** : Règle udev Linux statique.
*   **Proposed Changes** : Accorder `TAG+="uaccess"` et `ENV{ID_MM_DEVICE_IGNORE}="1"` aux périphériques USB série VID `303a` (Espressif), `10c4` (CP210x), `1a86` (CH340/CH9102) et `0403` (FTDI).

#### 8. `src/esp32_setup/__init__.py` et `src/esp32_setup/udev_helper.py` (Create)
*   **Type / Scope** : Détection ports série & permissions Linux (Python).
*   **Proposed Changes** : Implémenter `list_serial_ports() -> List[str]`, `diff_new_ports(before, after) -> List[str]`, `check_port_access(port) -> bool`, `is_udev_rule_installed() -> bool` et `install_udev_rule_via_pkexec() -> Tuple[bool, str]` (installation du fichier statique `resources/99-wt9011-esp32.rules` sans interpolation shell, suivie de `udevadm control --reload-rules` et `udevadm trigger`).

#### 9. `src/esp32_setup/nvs_builder.py` (Create)
*   **Type / Scope** : Générateur NVS v2 ESP-IDF en Python pur (Python / `struct` + `zlib`).
*   **Proposed Changes** : Implémenter `derive_ssid_from_mac(mac: str) -> str` (`WT9011-Relay-XXXX`), `generate_wpa2_password(length: int = 16) -> str` (via `secrets.choice`), et `build_nvs_partition(ssid: str, password: str, ble_mac: str = "", size: int = 0x5000) -> bytes` produisant une partition NVS v2 valide (page 0 active, en-tête + CRC32, bitmap d'états, namespace `"wt9011"`, clés chaîne `"ssid"`, `"pass"`, optionnel `"ble_mac"`).

#### 10. `src/esp32_setup/release_client.py` (Create)
*   **Type / Scope** : Client GitHub Releases & cache local (Python / `urllib` + `hashlib`).
*   **Proposed Changes** : Implémenter `fetch_latest_firmware_release(repo="smilebob/wt9011dcl-gnome")`, `download_and_verify(chip, mode, cache_dir)` téléchargeant `.bin` + `SHA256SUMS.txt` en HTTPS, vérifiant le digest SHA-256 avant déplacement atomique dans `$XDG_CACHE_HOME/wt9011dcl-gnome/firmware/<tag>/`, et `find_cached_firmware(chip, mode)` pour usage hors-ligne.

#### 11. `src/esp32_setup/flasher.py` (Create)
*   **Type / Scope** : Wrapper sous-processus `esptool` (Python / `subprocess`).
*   **Proposed Changes** : Implémenter `detect_chip(port) -> ChipInfo(chip, mac)` (`esp32-s3` / `esp32-c3` + MAC eFuse), `patch_nvs_into_merged(merged_bin: bytes, nvs_bin: bytes, offset: int = 0x9000) -> bytes`, et `ESP32Flasher.flash(port, chip, bin_path, mode, nvs_bytes, on_progress)` invoquant `sys.executable -m esptool` avec `--flash_mode dio --flash_size 4MB`, lecture ligne par ligne de la progression `(XX %)`, et `cancel()` via `SIGTERM`.

#### 12. `src/esp32_setup/wifi_provisioner.py` (Create)
*   **Type / Scope** : Provisionnement NetworkManager & sonde UDP (Python).
*   **Proposed Changes** : Implémenter `configure_nmcli_softap(ssid, password, connect=True) -> Tuple[bool, str]` (`ipv4.never-default yes`, `connection.autoconnect no`, arguments en liste sans shell), `build_wifi_qr_payload(ssid, password) -> str`, et `probe_relay_udp(host="192.168.4.1", port=5555, timeout_s=5.0) -> bool` (envoie `b"WTHB"`, attend `b"WTOK"`).

#### 13. `src/esp32_setup/__main__.py` (Create)
*   **Type / Scope** : Interface CLI avancée (Python / `argparse`).
*   **Proposed Changes** : Exposer `python3 -m src.esp32_setup` avec `--mode setup|update`, `--port`, `--bin`, `--no-wifi`, `--probe-only`, `--install-udev`.

#### 14. `tests/test_esp32_setup.py` (Create)
*   **Type / Scope** : Suite de tests unitaires Phase 2 (`unittest` / `pytest`).
*   **Proposed Changes** : Tester la structure binaire + CRC32 de `nvs_builder.py`, le patch `0x9000` dans `merged.bin`, la vérification/rejet SHA-256 et le cache de `release_client.py`, le parsing `chip_id`/`read_mac`/progression/annulation sur `esptool` mocké, le diff de ports `udev_helper.py`, `nmcli` mocké + sonde UDP localhost `WTHB`→`WTOK`, et l'ignorance de `WTOK` dans `ESP32UDPSource`.
*   **Checkpoint Phase 2** : `python3 -m compileall -q main.py src tests && python3 -m unittest discover -s tests -p "test_*.py" -v`

---

### Phase 3 : Assistant Modal GTK4 (`src/ui/esp32_wizard.py`) & Intégration UI

#### 15. `src/ui/esp32_wizard.py` (Create)
*   **Type / Scope** : Assistant graphique modal 5 étapes (Python / GTK4 / Libadwaita).
*   **Proposed Changes** : Implémenter `ESP32SetupWizard(Adw.Window)` en français avec `Gtk.Stack` linéaire :
    1. Branchement USB (diff ports + diagnostic câble charge-only / port USB-C S3 + bouton `pkexec` si `EACCES`).
    2. Détection puce S3/C3 + choix « Première installation » / « Mise à jour sans changer le Wi-Fi » + téléchargement GitHub / cache / `.bin` local.
    3. Progression flash `esptool` + bouton Annuler + aide visuelle `BOOT`+`RST` en cas d'échec sync.
    4. Configuration Wi-Fi `nmcli` + affichage SSID, mot de passe copiable et QR code Wi-Fi.
    5. Sonde UDP `WTHB`→`WTOK` affichant « Relais prêt ! ».

#### 16. `src/ui/window.py`, `src/ui/coach_view.py`, `src/ui/help_view.py`, `main.py` (Modify)
*   **Type / Scope** : Points d'entrée UI vers l'assistant (Python / GTK4).
*   **Proposed Changes** : Ajouter l'action `app.open_esp32_wizard` dans `main.py`, l'entrée de menu « Configurer un relais ESP32 » dans `src/ui/window.py`, un bouton « Configurer ESP32 » dans `CoachView` (affiché quand la source `esp32_udp` est sélectionnée), et un bouton d'ouverture dans `HelpView`.
*   **Checkpoint Phase 3** : `python3 -m compileall -q main.py src tests && python3 -c "import src.ui.esp32_wizard, src.ui.window" && python3 -m unittest discover -s tests -p "test_*.py" -v`

---

### Phase 4 : Mode d'Emploi Illustré Utilisateur Lambda & Documentation Développeur

#### 17. `docs/USER_GUIDE.md` et `DEVELOPER_GUIDE.md` (Modify)
*   **Type / Scope** : Documentation utilisateur et développeur (Markdown).
*   **Proposed Changes** :
    *   `docs/USER_GUIDE.md` : remplacer la section technique PlatformIO par un pas-à-pas grand public « Configurer un ESP32 neuf en 5 minutes sans terminal » (checklist matériel/câble, ports S3/C3, étapes de l'assistant, QR code, dépannage visuel), avec encart séparé pour le mode CLI avancé.
    *   `DEVELOPER_GUIDE.md` : documenter `src/esp32_setup/`, la structure binaire NVS v2, le patch `0x9000`, la règle `udev` (`ModemManager`) et la publication GitHub Actions `firmware-v*`.
*   **Checkpoint Phase 4** : Revue complète des liens et commandes + `python3 -m unittest discover -s tests -p "test_*.py" -v`.

### Verification Plan

*   **Compilation/Build** : `python3 -m compileall -q main.py src tests` + import GTK4 `src.ui.esp32_wizard` + compilation CI PlatformIO (`esp32-s3-release` et `esp32-c3-release`).
*   **Unit Tests** : `python3 -m unittest discover -s tests -p "test_*.py" -v` (couvrant `nvs_builder`, `release_client`, `flasher`, `udev_helper`, `wifi_provisioner`, `WTOK` dans `ESP32UDPSource`).
*   **Static Analysis & Linting** : `ruff check src/ tests/ main.py` (code de retour `0`).
*   **Test Coverage Requirement** : `>= 80 %` sur `src/esp32_setup/`.
*   **Validation Matérielle** : test sur un ESP32-S3 ou ESP32-C3 vierge sur un poste Debian/GNOME sans règle `udev` préalable, vérifiant le parcours complet CUJ 1 (brancher → `pkexec` → flash + NVS → `nmcli` → `WTOK` → réception télémétrie WT9011DCL) et CUJ 3 (mise à jour `app-only` préservant le SSID/mot de passe).

--------------------------------------------------------------------------------

*Drafted with EGM*
