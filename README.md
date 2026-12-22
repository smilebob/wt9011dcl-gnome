# Application Moniteur GNOME pour Capteur Bluetooth WT9011DCL

Application native pour le bureau **GNOME** (développée avec **Python 3**, **GTK4**, **Libadwaita**, **Cairo**, **NumPy** et **Bleak**) permettant d'interfacer, d'afficher en temps réel sous forme de **courbes dynamiques 60 FPS** et d'analyser la **locomotion équine (Mode Coach)** à partir du capteur inertiel 9-axes **WitMotion WT9011DCL**.

---

## 🌟 Fonctionnalités Principales

1. **📊 Courbes & Graphiques en Temps Réel** :
   - Tracer en direct les **Angles d'Euler** (Roulis/Roll, Tangage/Pitch, Lacet/Yaw).
   - Tracer l'**Accélération triaxiale** ($A_x, A_y, A_z$ en $g$, échelle 16g).
   - Tracer la **Vitesse angulaire / Gyroscope** ($\omega_x, \omega_y, \omega_z$ en $^\circ/\text{s}$, échelle 2000°/s).
   - Tracer la **Température interne** du capteur.
   - Fenêtre temporelle personnalisable (5s, 10s, 30s, 60s), pause/reprise et réinitialisation des tracés.

2. **🧊 Visualisation 3D Dynamique** :
   - Représentation 3D en temps réel de l'orientation spatiale du module WT9011DCL avec les repères X, Y, Z.

3. **📡 Scanner & Connexion Bluetooth Low Energy (BLE)** :
   - Détection automatique et connexion aux périphériques BLE WitMotion à proximité.
   - Mode de **Simulation Hors-Ligne (50 Hz)** intégré pour tester l'application sans capteur physique branché.

4. **💾 Enregistrement & Exportation CSV** :
   - Horodatage haute précision (timestamping) et enregistrement continu des télémétries.
   - Exportation complète au format `.csv` (Timestamp, Accélérations, Gyroscope, Angles, Magnétomètre, Quaternions, Température, Batterie).

5. **⚙️ Étalonnage & Calibration** :
   - Envoi direct de commandes de calibration du gyroscope (Zéro gyro) au capteur via le menu d'action GNOME.

6. **🐎 Mode Coach — Suivi Temps Réel de la Locomotion Équine** :
   - **Fixation recommandée** : un seul WT9011DCL fixé à la sangle, au niveau du sternum, **port USB-C / repère `+X` orienté vers le poitrail (avant)**.
   - **Sources interchangeables sans écrasement UI** : BLE direct PC (longe / courte portée), **relais matériel ESP32-C3/S3 en mode SoftAP** (pont unidirectionnel BLE → UDP `5555` avec redondance glissante pour couvrir une carrière 20×60 m), simulateur hors-ligne et relecture CSV.
   - **Indicateurs en direct** : allure (`ARRET`, `PAS`, `TROT`, `GALOP`), sens de piste (`LIGNE DROITE`, `PISTE À GAUCHE`, `PISTE À DROITE`), pied de galop avec alerte `CONTRE-GALOP`, et dérive d'asymétrie au trot en ligne droite par rapport à la référence glissante du cheval (activée après **5 séances valides**, avec atténuation du biais du trot enlevé et détection de glissement de sangle).
   - **Profils multi-chevaux locaux** : stockage SQLite dans `~/.local/share/wt9011dcl-gnome/equine.db` et archives CSV par cheval.

### Configuration Linux NetworkManager pour le SoftAP ESP32
Pour éviter que NetworkManager ne déconnecte le PC du réseau `WT9011-Relay` (sans accès Internet) :
```bash
nmcli connection modify "WT9011-Relay" ipv4.never-default yes
```

---

## 📂 Architecture du Projet

- [`main.py`](file:///home/pierre/Projets/wt9011dcl-gnome/main.py) : Point d'entrée de l'application `Adw.Application`.
- [`src/protocol.py`](file:///home/pierre/Projets/wt9011dcl-gnome/src/protocol.py) : Analyseur de trames binaires WitMotion (`0x55 0x51`, `0x52`, `0x53`, `0x54`, `0x59`, `0x61`).
- [`src/ble_manager.py`](file:///home/pierre/Projets/wt9011dcl-gnome/src/ble_manager.py) : Client asynchrone Bleak intégré avec la boucle d'événements GLib/GTK.
- [`src/simulator.py`](file:///home/pierre/Projets/wt9011dcl-gnome/src/simulator.py) : Générateur de signaux de test pour le mode démonstration hors-ligne.
- [`src/recorder.py`](file:///home/pierre/Projets/wt9011dcl-gnome/src/recorder.py) : Gestionnaire d'enregistrement et exportateur de fichiers CSV.
- [`src/ui/window.py`](file:///home/pierre/Projets/wt9011dcl-gnome/src/ui/window.py) : Fenêtre principale Libadwaita (HeaderBar, ViewSwitcher, Toast Overlay).
- [`src/telemetry_source.py`](file:///home/pierre/Projets/wt9011dcl-gnome/src/telemetry_source.py) : Interface commune `TelemetrySource` (BLE direct, ESP32 UDP, relecture CSV).
- [`src/esp32_udp_source.py`](file:///home/pierre/Projets/wt9011dcl-gnome/src/esp32_udp_source.py) : Récepteur UDP port `5555` avec heartbeat unicast `WTHB`, `boot_id` et déduplication glissante.
- [`src/csv_replay_source.py`](file:///home/pierre/Projets/wt9011dcl-gnome/src/csv_replay_source.py) : Relecture hors-ligne des fichiers CSV `DataRecorder`.
- [`src/equine/`](file:///home/pierre/Projets/wt9011dcl-gnome/src/equine) : Moteur DSP équin NumPy pur (`models.py`, `dsp.py`, `engine.py`).
- [`src/storage/horse_store.py`](file:///home/pierre/Projets/wt9011dcl-gnome/src/storage/horse_store.py) : Base SQLite multi-chevaux et référence glissante sur 5+ séances.
- [`src/ui/coach_view.py`](file:///home/pierre/Projets/wt9011dcl-gnome/src/ui/coach_view.py) : Vue « Mode Coach » GTK4 à fort contraste (lecture 2 m).
- [`src/ui/curves_view.py`](file:///home/pierre/Projets/wt9011dcl-gnome/src/ui/curves_view.py) : Composant de rendu des courbes 60 FPS en Cairo natif.
- [`firmware/esp32_relay/`](file:///home/pierre/Projets/wt9011dcl-gnome/firmware/esp32_relay) : Firmware PlatformIO ESP32-S3/C3 (NimBLE → SoftAP UDP unidirectionnel).
- [`src/ui/dashboard.py`](file:///home/pierre/Projets/wt9011dcl-gnome/src/ui/dashboard.py) : Cartes d'affichage des jauges numériques directes.
- [`src/ui/orientation_view.py`](file:///home/pierre/Projets/wt9011dcl-gnome/src/ui/orientation_view.py) : Rendu 3D de l'orientation spatiale du boîtier.
- [`src/ui/scanner_view.py`](file:///home/pierre/Projets/wt9011dcl-gnome/src/ui/scanner_view.py) : Vue du scanner Bluetooth et bascule du mode simulation.
- [`src/ui/recording_view.py`](file:///home/pierre/Projets/wt9011dcl-gnome/src/ui/recording_view.py) : Interface de suivi et d'enregistrement du journal CSV.

---

## 🚀 Lancement de l'Application

Depuis le terminal :
```bash
python3 /home/pierre/Projets/wt9011dcl-gnome/main.py
```
L'application est également disponible directement dans le menu des applications de votre environnement GNOME sous le nom **WT9011DCL Moniteur Bluetooth**.

---

## 📚 Documentation Complète

- **[Guide Utilisateur Exhaustif (`docs/USER_GUIDE.md`)](file:///home/pierre/Projets/wt9011dcl-gnome/docs/USER_GUIDE.md)** : montage du capteur sur le cheval, configuration BLE direct & relais ESP32 SoftAP, prise en main du Mode Coach, référence 5 séances, trot enlevé et dépannage.
- **[Guide Développeur Avancé (`DEVELOPER_GUIDE.md`)](file:///home/pierre/Projets/wt9011dcl-gnome/DEVELOPER_GUIDE.md)** : architecture multi-threads, protocoles binaires WitMotion & UDP ESP32 (19 octets), mathématiques du pipeline DSP NumPy, schéma SQLite, firmware PlatformIO et tests.
- **[Document de Conception (`docs/designs/equine-locomotion-monitoring.md`)](file:///home/pierre/Projets/wt9011dcl-gnome/docs/designs/equine-locomotion-monitoring.md)** : spécification complète, risques/mitigations et plan d'implémentation.
