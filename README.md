# Application Moniteur GNOME pour Capteur Bluetooth WT9011DCL

Application native pour le bureau **GNOME** (développée avec **Python 3**, **GTK4**, **Libadwaita**, **Matplotlib** et **Bleak**) permettant d'interfacer et d'afficher en temps réel sous forme de **courbes dynamique** les données du capteur inertiel 9-axes **WitMotion WT9011DCL**.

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

---

## 📂 Architecture du Projet

- [`main.py`](file:///home/pierre/Projets/wt9011dcl-gnome/main.py) : Point d'entrée de l'application `Adw.Application`.
- [`src/protocol.py`](file:///home/pierre/Projets/wt9011dcl-gnome/src/protocol.py) : Analyseur de trames binaires WitMotion (`0x55 0x51`, `0x52`, `0x53`, `0x54`, `0x59`, `0x61`).
- [`src/ble_manager.py`](file:///home/pierre/Projets/wt9011dcl-gnome/src/ble_manager.py) : Client asynchrone Bleak intégré avec la boucle d'événements GLib/GTK.
- [`src/simulator.py`](file:///home/pierre/Projets/wt9011dcl-gnome/src/simulator.py) : Générateur de signaux de test pour le mode démonstration hors-ligne.
- [`src/recorder.py`](file:///home/pierre/Projets/wt9011dcl-gnome/src/recorder.py) : Gestionnaire d'enregistrement et exportateur de fichiers CSV.
- [`src/ui/window.py`](file:///home/pierre/Projets/wt9011dcl-gnome/src/ui/window.py) : Fenêtre principale Libadwaita (HeaderBar, ViewSwitcher, Toast Overlay).
- [`src/ui/curves_view.py`](file:///home/pierre/Projets/wt9011dcl-gnome/src/ui/curves_view.py) : Composant de rendu des courbes avec Matplotlib GTK4Agg.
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
