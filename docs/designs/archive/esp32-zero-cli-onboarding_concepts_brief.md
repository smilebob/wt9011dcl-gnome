# Provisionnement Clé-en-Main d'un ESP32-S3 / ESP32-C3 Vierge dans `wt9011dcl-gnome`

* **Author:** smilebob
* **Date:** 2026-12-22

## Overview

Permettre à un utilisateur non-technicien (coach équestre) de configurer un **ESP32-S3 ou ESP32-C3 neuf sorti de sa boîte sans aucune ligne de commande**, via un assistant graphique intégré à `wt9011dcl-gnome` (doublé d'un outil CLI partageant le même cœur Python pour les utilisateurs avancés) et un mode d'emploi illustré simple. Le système s'appuie sur des binaires précompilés (S3 + C3 + `SHA256SUMS.txt`) générés par GitHub Actions et téléchargés depuis GitHub Releases (avec cache local hors-ligne), gère les permissions USB Linux (`udev` + `ModemManager`), flashe la carte via `esptool`, provisionne un SSID unique (`WT9011-Relay-XXXX`) + mot de passe WPA2 en NVS sans recompilation, et configure la connexion Wi-Fi SoftAP sur Linux.

## Analysis

### Objections et risques majeurs identifiés par les Goldfishes

1. **Piège USB-CDC natif vs UART0 sur ESP32-S3 / ESP32-C3** :
   Dans `firmware/esp32_relay/platformio.ini`, aucun `build_flag` CDC n'est défini et `main.cpp` utilise `Serial.begin(115200)`. Sans `-DARDUINO_USB_CDC_ON_BOOT=1`, `Serial` est muet sur le port USB-C natif (`/dev/ttyACM*`) ; avec ce flag, il devient muet sur le port UART des cartes double-port (`ESP32-S3-DevKitC-1`). Un protocole de provisionnement Wi-Fi *post-flash sur port série* bloquerait donc silencieusement sur la moitié des cartes du commerce.

2. **Capture du port `/dev/ttyACM*` par `ModemManager` sous GNOME** :
   Sur Debian/Ubuntu/Fedora, `ModemManager` sonde les périphériques USB Espressif (`303a:1001`) pendant 5 à 15 s au branchement, faisant échouer `esptool`. La règle `udev` doit impérativement inclure `ENV{ID_MM_DEVICE_IGNORE}="1"` en plus de `TAG+="uaccess"` pour Espressif (`303a`) et les ponts USB-UART courants (`10c4`, `1a86`, `0403`).

3. **Écrasement de la partition NVS lors des mises à jour firmware** :
   Une image fusionnée `merge_bin` à l'adresse `0x0` remplit l'espace jusqu'à `0x10000` avec `0xFF`, ce qui efface la partition NVS (`0x9000`) contenant le SSID et le mot de passe WPA2. Sans gestion dédiée (image app-only à `0x10000` ou réécriture coordonnée de la NVS), une mise à jour casserait le profil Wi-Fi déjà enregistré.

4. **Compatibilité flash 4 Mo / DIO et sécurité au démarrage vierge** :
   `platformio.ini` ne fige pas la version `espressif32` ni `board_build.flash_mode = dio` / table de partitions 4 Mo (risque d'échec de boot sur les clones 4 Mo DIO). De plus, `main.cpp` retombe aujourd'hui sur `CHANGE_ME_WPA2_PASS` en l'absence de `secrets.h` : un binaire release ne doit jamais diffuser un mot de passe par défaut en clair.

5. **Réalité matérielle et réseau de l'utilisateur lambda** :
   - Câbles USB-C « charge uniquement » (LED allumée, aucun `/dev/tty*`), mauvais port USB sur les S3 double-port, et passage manuel en bootloader (`BOOT` + `RST`).
   - Radio Wi-Fi unique sur PC portable : il faut télécharger et vérifier le `.bin` **avant** de basculer sur le SoftAP, et garder un cache local hors-ligne.
   - Vérification finale sans capteur cheval allumé : aujourd'hui l'ESP32 ne répond pas sur UDP si aucun WT9011DCL n'est connecté ; un accusé de réception léger `"WTHB"` → `"WTOK"` permettrait de valider le relais directement sur le bureau.

6. **Ergonomie & surface `pkexec` / Packaging** :
   - `MainWindow` compte déjà 8 onglets dans `Adw.ViewStack` : l'assistant doit être une fenêtre/boîte modale (`Adw.Window`/`Adw.Dialog`), pas un 9e onglet.
   - Ne jamais exécuter `pkexec sh -c "..."` avec des entrées variables ; limiter l'élévation à une règle `udev` statique et uniquement lorsque le port détecté renvoie `EACCES`.

### Contradictions inventives (TRIZ) et Résultat Final Idéal

- **Identifiants Wi-Fi uniques par carte vs binaire générique précompilé** → *Action préalable + Fusion* : générer sur le PC hôte la petite partition binaire NVS (20 Ko) contenant le SSID unique `WT9011-Relay-XXXX` (dérivé de l'adresse MAC eFuse déjà lue par `esptool` lors de la détection de puce) et un mot de passe WPA2 aléatoire, puis **la flasher à `0x9000` dans la même commande `esptool` que le firmware**. Zéro protocole série C++, zéro problème CDC/UART, opération atomique.
- **Zéro saisie de mot de passe vs réutilisation sur un second appareil** → *Segmentation* : créer automatiquement le profil NetworkManager (`ipv4.never-default yes`) sur le PC qui configure la carte, et afficher en fin d'assistant un QR code Wi-Fi + mot de passe imprimable.

**Résultat Final Idéal** : Le coach branche son ESP32 neuf en USB, ouvre l'assistant dans `wt9011dcl-gnome`, clique sur un bouton, attend ~30 secondes, débranche la carte ; son PC se connecte automatiquement à son réseau unique `WT9011-Relay-XXXX` et confirme « Relais prêt ! » sans aucun terminal ni saisie de mot de passe.

## Goals vs. Non-Goals

* **In-Scope Goals (v1) :**
  * Workflow GitHub Actions CI reproductible (`espressif32` épinglé, `flash_mode = dio`, partition 4 Mo) publiant sur GitHub Releases les binaires `esp32-s3` et `esp32-c3` (merged + app-only) et `SHA256SUMS.txt`.
  * Module cœur partagé (`src/esp32_setup/`) consommé à la fois par l'assistant GTK4 et par un outil CLI (`python3 -m src.esp32_setup`) : détection port/câble (avant/après branchement), vérification/installation `udev` (`TAG+="uaccess"` + `ID_MM_DEVICE_IGNORE=1`), détection puce via `esptool` en sous-processus, téléchargement + vérification SHA-256 + cache XDG, génération NVS hôte + flash, configuration NetworkManager (`nmcli` avec repli QR/texte) et test de liaison UDP (`WTHB` → `WTOK`).
  * Mise à jour firmware `main.cpp` : lecture des identifiants Wi-Fi depuis NVS (`Preferences`), suppression du mot de passe par défaut en release, et réponse légère `WTOK` au heartbeat `WTHB`.
  * Assistant graphique modal GTK4/Libadwaita en français lancé depuis le menu principal, `CoachView` et `HelpView`, plus mode d'emploi illustré ultra-simple.

* **Out-of-Scope Non-Goals (v1) :**
  * Mises à jour OTA en Wi-Fi (flash USB uniquement en v1).
  * Appairage BLE par adresse MAC fixe du capteur cheval (clé NVS `ble_mac` réservée pour v2).
  * Support Windows / macOS (Linux GNOME + `udev` + NetworkManager uniquement).
  * Mode Wi-Fi client (STA) ou IP personnalisée (SoftAP `192.168.4.1` UDP `5555` conservé).

## Alternatives Weighed

* **Provisionnement NVS : Partition NVS générée sur le PC et flashée à `0x9000` (proposé) vs protocole série USB post-flash** :
  * *Série USB post-flash* : échoue selon la variante CDC-on-boot vs UART0 des cartes S3/C3, impose un parseur série C++ et une attente de ré-énumération USB fragile.
  * *Partition NVS générée sur l'hôte* : atomique dans la même passe `esptool`, indépendant du routage `Serial`, re-provisionnement en 1 s.
* **Intégration `esptool` : Sous-processus (`sys.executable -m esptool`) vs import API interne Python** :
  * *Sous-processus* : isolé des changements cassants `esptool` v4/v5, annulable proprement (`SIGTERM`), aucun blocage de la boucle GTK.
* **Emplacement UI : Boîte/fenêtre modale (`Adw.Window`/`Adw.Dialog`) vs 9e onglet `Adw.ViewStack`** :
  * *Fenêtre modale* : évite de surcharger les 8 onglets existants pour un flux de configuration ponctuel.
* **Configuration Wi-Fi : `nmcli` (avec repli SSID/mot de passe/QR) vs `Gio.DBus` NetworkManager** :
  * *`nmcli`* : identique en GUI et CLI, trivial à mocker en tests unitaires, repli propre si absent.

## Key Decisions & Staging for Next Steps

Décisions actées pour `/egm-draft` :

1. **Provisionnement NVS (acté)** : Génération de la partition binaire NVS (20 Ko) sur le PC hôte (SSID unique `WT9011-Relay-XXXX` dérivé de la MAC eFuse lue par `esptool` + mot de passe WPA2 aléatoire) flashée à `0x9000` dans la même commande `esptool` (zéro protocole série C++). Rejeté par l'auteur : protocole série USB post-flash.
2. **Mises à jour firmware (acté)** : Publier à la fois les binaires fusionnés (`0x0`, premier flash) et app-only (`0x10000`, mise à jour sans écraser la NVS `0x9000`).
3. **Validation bout-en-bout sans capteur cheval (acté)** : Ajouter une réponse UDP de 4 octets (`WTHB` → `WTOK`) côté ESP32 pour que l'assistant puisse confirmer « Relais prêt ! » dès le bureau.
4. **Cible Linux & permissions (acté)** : Linux GNOME natif (hors Flatpak en v1) ; règle `udev` statique avec `TAG+="uaccess"` et `ENV{ID_MM_DEVICE_IGNORE}="1"` installée via `pkexec` uniquement si le port est inaccessible (`EACCES`), plus mode CLI pour utilisateurs avancés.
5. **Releases GitHub (acté)** : Dépôt `smilebob/wt9011dcl-gnome`, tags dédiés `firmware-vX.Y.Z`, téléchargement HTTPS + vérification `SHA256SUMS.txt` + cache local `$XDG_CACHE_HOME/wt9011dcl-gnome/firmware/` (et option fichier `.bin` local hors-ligne).
