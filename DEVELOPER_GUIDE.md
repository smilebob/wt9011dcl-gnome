# 📘 Guide Développeur Explicatif & Manuel Technique Approfondi
## Application GNOME Moniteur WitMotion WT9011DCL-BT5.0

Bienvenue dans le manuel technique détaillé du projet **WT9011DCL GNOME Monitor**. Ce document s'adresse aux développeurs de tous niveaux (du débutant souhaitant apprendre GTK4/Python à l'ingénieur embarqué/mécatronique). Il détaille la totalité des concepts mathématiques, réseau, protocolaire et graphiques nécessaires pour s'approprier et faire évoluer le projet à 100%.

---

## 📑 Table des Matières
1. [Vue d'Ensemble & Architecture Événementielle](#1-vue-densemble--architecture-événementielle)
2. [Structure Exhaustive du Code Source](#2-structure-exhaustive-du-code-source)
3. [Cheminement d'Exécution & Tracé des Appels de Fonctions](#3-cheminement-dexécution--tracé-des-appels-de-fonctions)
4. [Fondements Mathématiques, Physiques & Repères](#4-fondements-mathématiques-physiques--repères)
5. [Spécification Approfondie du Protocole WitMotion WT9011DCL](#5-spécification-approfondie-du-protocole-witmotion-wt9011dcl)
6. [Architecture GTK4, Libadwaita & Threading Asyncio](#6-architecture-gtk4-libadwaita--threading-asyncio)
7. [Analyse Détaillée des 3 Moteurs de Rendu Cairo Native](#7-analyse-détaillée-des-3-moteurs-de-rendu-cairo-native)
8. [Guide d'Extension & Tutoriels de Développement](#8-guide-dextension--tutoriels-de-développement)
9. [Guide de Dépannage, Logs & Diagnostique](#9-guide-de-dépannage-logs--diagnostique)

---

## 1. Vue d'Ensemble & Architecture Événementielle

L'application suit une **architecture en couches à responsabilité unique**, combinant la programmation asynchrone (pour le réseau Bluetooth LE) et la programmation événementielle réactive (pour l'interface GNOME GTK4).

```mermaid
graph TD
    subgraph Couche Matérielle & Réseau
        A[Capteur Physique WT9011DCL] -->|Notifications BLE 5.0| B(Bleak Client / Thread Asyncio)
        S[Simulateur Synthetique 50Hz] -.->|Trames Virtuelles| B
    end

    subgraph Couche Traitement & Décodage
        B -->|Octets Bruts 0x55 0x61| C(WitMotionParser / protocol.py)
        C -->|Instantané Immutable SensorData| D[Dispatcher Zéro-Latence BLEManager]
    end

    subgraph Couche Interface Utilisateur GTK4 / Libadwaita
        D -->|GLib.idle_add / 60 FPS| E[MainWindow / window.py]
        E --> F[Tableau de Bord / dashboard.py]
        E --> G[Courbes Cairo / curves_view.py]
        E --> H[Vue 3D Cairo / orientation_view.py]
        E --> I[Boussole Cairo / compass_view.py]
        E --> J[Enregistreur CSV / recorder.py]
        E --> K[Aide & Guide / help_view.py]
    end
```

### Principes Majeurs de Conception :
- **Non-blocage du Thread Graphique** : La boucle asynchrone Bluetooth (`Bleak`) s'exécute dans un thread d'arrière-plan distinct. Le thread principal GTK4 s'occupe exclusivement du rendu visuel et des événements utilisateur.
- **Pattern Dispatcher Zéro-Latence** : Les notifications Bluetooth arrivant à 50-200 Hz ne provoquent aucun ralentissement. Seule la dernière trame reçue est transmise à l'interface GTK4 lors du tick d'affichage de 60 Hz.
- **Immuabilité des Données** : Chaque échantillon `SensorData` généré par le parser est une copie autonome évitant les effets de bord liés aux mutations concurrentes entre threads.

---

## 2. Structure Exhaustive du Code Source

```text
wt9011dcl-gnome/
├── main.py                          # Point d'entrée principal (Adw.Application)
├── style.css                        # Styles CSS personnalisés Libadwaita
├── README.md                        # Presentation utilisateur
├── DEVELOPER_GUIDE.md               # Le présent guide développeur
├── org.gnome.WT9011DCLMonitor.desktop # Lanceur d'application GNOME Desktop
└── src/
    ├── __init__.py
    ├── logger.py                    # Système de journalisation (Console + Fichiers)
    ├── protocol.py                  # Parser protocolaire binaire WitMotion officiel
    ├── ble_manager.py               # Gestionnaire BLE asynchrone (Bleak) & Dispatcher
    ├── simulator.py                 # Générateur de données de test (50 Hz)
    ├── recorder.py                  # Exportateur Télémétrique CSV
    └── ui/
        ├── __init__.py
        ├── window.py                # Fenêtre Adw.ApplicationWindow & Navigation
        ├── dashboard.py             # Tableau de bord (Jauges & Normes vectorielles)
        ├── curves_view.py           # Moteur 60 FPS de tracé de courbes Cairo
        ├── orientation_view.py      # Moteur de rendu 3D isométrique Cairo
        ├── compass_view.py          # Moteur de boussole rotative Cairo
        ├── scanner_view.py          # Vue du scanner Bluetooth BLE & Commutateur Sim
        ├── recording_view.py        # Contrôles de l'enregistreur CSV
        └── help_view.py             # Manuel utilisateur et documentation des unités
```

---

## 3. Cheminement d'Exécution & Tracé des Appels de Fonctions

Voici la séquence exacte des événements qui se produisent du démarrage de l'application jusqu'à l'affichage d'une trame du capteur :

### 3.1. Phase d'Initialisation (Startup)
1. L'utilisateur lance `python3 main.py`.
2. `main.py` appelle `setup_logging()` dans `src/logger.py` pour ouvrir les fichiers de logs `app.log`.
3. `main.py` instancie `WT901Application` (sous-classe de `Adw.Application`).
4. GTK4 déclenche le signal `do_activate()`.
5. `do_activate()` instancie `MainWindow(app)` dans `src/ui/window.py`.
6. `MainWindow.__init__()` instancie :
   - `BLEManager()` : démarre le thread d'arrière-plan `asyncio`.
   - `SensorSimulator()` : prépare le générateur 50 Hz.
   - `DataRecorder()` : prépare l'exportateur CSV.
   - Les 7 vues graphiques dans `self.view_stack` (`DashboardView`, `CurvesView`, etc.).
7. Par défaut, `sim_switch_row.set_active(True)` active le mode simulation pour alimenter immédiatement l'interface en données de test.

### 3.2. Séquence de Réception d'une Trame Bluetooth BLE
1. Le capteur physique envoie une notification GATT (20 octets) sur la caractéristique `0000ffe4...`.
2. La callback `_ble_notification_handler()` dans `src/ble_manager.py` reçoit les octets sur le thread `asyncio`.
3. `_ble_notification_handler()` transmet les octets à `self.parser.feed(raw_bytes)` dans `src/protocol.py`.
4. `WitMotionParser.feed()` découpe le tampon binaire, vérifie le header `0x55 0x61`, extrait les 9 entiers signés 16-bits (int16), applique les diviseurs d'échelle et génère une structure immuable `SensorData`.
5. `parser` notifie `BLEManager._on_parsed_data(data)`.
6. `BLEManager` met à jour `self.latest_sensor_data = data` et planifie `GLib.idle_add(self._dispatch_latest_ui_data)` (une seule fois par tick de boucle principale).
7. Sur le thread principal GTK4, `_dispatch_latest_ui_data()` invoque `MainWindow._on_sensor_data(data)`.
8. `MainWindow._on_sensor_data()` distribue l'échantillon aux 5 composants :
   - `dashboard_view.update_data(data)` $\rightarrow$ met à jour les libellés des cartes GTK.
   - `curves_view.add_data(data)` $\rightarrow$ ajoute au buffer glissant `deque` et appelle `drawing_area.queue_draw()`.
   - `orientation_view.set_angles(...)` $\rightarrow$ met à jour Roll/Pitch/Yaw et appelle `drawing_area.queue_draw()`.
   - `compass_view.set_data(...)` $\rightarrow$ met à jour le cap et appelle `drawing_area.queue_draw()`.
   - `recorder.add_sample(data)` $\rightarrow$ écrit une ligne dans le fichier CSV si l'enregistrement est actif.

---

## 4. Fondements Mathématiques, Physiques & Repères

### 4.1. Matrice de Rotation d'Euler (Repère Roulis-Tangage-Lacet)
L'orientation du capteur dans l'espace 3D est définie par les trois angles de Tait-Bryan (angles d'Euler) :
- **$\phi$ (Roll / Roulis)** : Rotation autour de l'axe longitudinal $X$ ($\pm 180^\circ$).
- **$\theta$ (Pitch / Tangage)** : Rotation autour de l'axe transversal $Y$ ($\pm 90^\circ$).
- **$\psi$ (Yaw / Lacet)** : Rotation autour de l'axe vertical $Z$ ($\pm 180^\circ$).

La matrice de rotation globale $R \in \mathbb{R}^{3 \times 3}$ combinant les 3 rotations s'écrit :

$$R = R_z(\psi) \cdot R_y(\theta) \cdot R_x(\phi)$$

Où :

$$R_x(\phi) = \begin{bmatrix} 1 & 0 & 0 \\ 0 & \cos\phi & -\sin\phi \\ 0 & \sin\phi & \cos\phi \end{bmatrix}, \quad R_y(\theta) = \begin{bmatrix} \cos\theta & 0 & \sin\theta \\ 0 & 1 & 0 \\ -\sin\theta & 0 & \cos\theta \end{bmatrix}, \quad R_z(\psi) = \begin{bmatrix} \cos\psi & -\sin\psi & 0 \\ \sin\psi & \cos\psi & 0 \\ 0 & 0 & 1 \end{bmatrix}$$

Pour appliquer cette rotation à un sommet 3D $v = [x, y, z]^T$, on calcule le vecteur transformé $v'$ :

$$v' = R \cdot v$$

Dans `orientation_view.py`, cette multiplication matricielle est réalisée de manière vectorisée via **NumPy** : `rot_verts = vertices @ R.T`.

### 4.2. Quaternions d'Orientation ($Q_0, Q_1, Q_2, Q_3$)
Les quaternions représentent l'attitude spatiale sous forme d'un hypercomplexe à 4 dimensions $q = q_0 + q_1 i + q_2 j + q_3 k$, évitant la singularité du *gimbal lock* (blocage du cardan lorsque $\theta = \pm 90^\circ$). La condition de normalisation est :

$$q_0^2 + q_1^2 + q_2^2 + q_3^2 = 1.0$$

### 4.3. Accélération Propre & Vecteur Gravité ($1.0g$)
Un accéléromètre MEMS ne mesure pas la vitesse de déplacement, mais la **force de réaction normale** exercée sur sa masse de épreuve.
Lorsque le capteur est immobile à plat sur une table :
- $A_x = 0.00g$
- $A_y = 0.00g$
- $A_z = +1.00g$ ($\approx 9.81 \text{ m/s}^2$)

La norme globale $\|A\|$ calculée dans `protocol.py` par :

$$\|A\| = \sqrt{A_x^2 + A_y^2 + A_z^2}$$

doit **toujours indiquer $1.000g$ à l'arrêt**, quelle que soit l'inclinaison du boîtier. Si le capteur est en mode accélération linéaire zéro-basée (où les octets bruts renvoient $0$), l'application reconstruit automatiquement le vecteur gravité théorique à partir des angles $\phi$ et $\theta$ :

$$A_x = -\sin(\theta)$$

$$A_y = \sin(\phi) \cos(\theta)$$

$$A_z = \cos(\phi) \cos(\theta)$$

---

## 5. Spécification Approfondie du Protocole WitMotion WT9011DCL

### 5.1. Décodage binaire des entiers signés en Complément à 2
En Python, les 2 octets d'un canal (ex: `AxL` et `AxH`) doivent être convertis en un entier signé 16 bits (`int16`, plage $-32768 \dots +32767$). C'est ce que réalise `struct.unpack('<h', payload)` où :
- `<` indique l'ordre Little-Endian (octet de poids faible en premier).
- `h` indique un entiers signé 16 bits (`short`).

### 5.2. Formules des diviseurs d'échelle (Datasheet WitMotion)

```python
# Accélération (g) : Plage ±16g -> 32768 / 16 = 2048 LSB/g
Ax = int16_raw / 32768.0 * 16.0

# Vitesse Angulaire (°/s) : Plage ±2000°/s -> 32768 / 2000 = 16.384 LSB/(°/s)
Wx = int16_raw / 32768.0 * 2000.0

# Angles d'Euler (°) : Plage ±180° -> 32768 / 180 = 182.044 LSB/°
Roll = int16_raw / 32768.0 * 180.0

# Magnétomètre (µT) : 150 LSB/µT
Hx = int16_raw / 150.0

# Température (°C) : 100 LSB/°C
Temp = int16_raw / 100.0
```

### 5.3. Trame d'Étalonnage Conforme WitMotion
Pour étalonner le capteur sans passer par le logiciel propriétaire Windows, l'application transmet la séquence de registres officielle :
1. **Déverrouillage EEPROM** : `FF AA 68 B5 88` (Écriture de la clé `0x88B5` au registre `0x68`).
2. **Commande d'Étalonnage** : `FF AA 01 01 00` (Registre `0x01` mis à `0x01` pour Accéléromètre à plat).
3. **Sauvegarde EEPROM** : `FF AA 00 00 00` (Écriture au registre `0x00` pour figer la configuration en mémoire flash).

---

## 6. Architecture GTK4, Libadwaita & Threading Asyncio

### 6.1. Widgets Principaux Libadwaita Utilisés
- **`Adw.Application`** : Gestionnaire de l'application GNOME. Initialisé avec `application_id=None` et `Gio.ApplicationFlags.NON_UNIQUE` pour permettre des lancements locaux sans conflit D-Bus.
- **`Adw.ApplicationWindow`** : Fenêtre principale supportant le système de thèmes clair/sombre et les overlays de notifications.
- **`Adw.HeaderBar`** & **`Adw.ViewSwitcherTitle`** : Barre de titre GNOME adaptative qui intègre les onglets de navigation lorsque la largeur est suffisante.
- **`Adw.ViewSwitcherBar`** : Barre d'onglets inférieure réactive qui s'affiche automatiquement sur les écrans étroits.
- **`Adw.PreferencesGroup`** & **`Adw.ActionRow`** : Composants de mise en page modernes offrant des lignes d'information élégantes avec des icônes et sous-titres.

---

## 7. Analyse Détaillée des 3 Moteurs de Rendu Cairo Native

### 7.1. Moteur 1 : Tracé de Courbes Télémétriques (`curves_view.py`)
- **Structure de Données Buffer** : Emploi de `collections.deque(maxlen=1000)` pour stocker l'historique glissant sans allocation mémoire dynamique.
- **Fenêtrage Temporel** : Filtrage des échantillons sur la plage $[t_{\text{actuel}} - t_{\text{fenêtre}}, t_{\text{actuel}}]$.
- **Calcul d'Échelle Automatique** : Détermination dynamique de `min_val` et `max_val` sur l'intervalle visible pour maximiser la résolution verticale.
- **Rendu Vectoriel** : Transformation des coordonnées temporelles $(t, v)$ en coordonnées pixel canvas $(p_x, p_y)$ puis tracé via `cr.line_to()` et `cr.stroke()`.

### 7.2. Moteur 2 : Rendu 3D Isométrique du Boîtier (`orientation_view.py`)
- **Modélisation Géométrique** : Définition des 8 sommets du boîtier WT9011DCL selon ses dimensions réelles ($32.5 \times 23.5 \times 11.6 \text{ mm}$).
- **Algorithme du Peintre (Depth Sorting)** : Tri des 6 faces selon la profondeur de leur centre projeté pour dessiner les faces arrières avant les faces avants.
- **Éclairage Lambertien** : Calcul de l'intensité lumineuse diffuse $I$ en fonction du produit scalaire entre la normale de la face $\vec{N}$ et le vecteur lumière $\vec{L}$ :

$$I = \max(0.2, \vec{N} \cdot \vec{L})$$

- **Détails Sérigraphiés** : Dessin vectoriel du port USB Type-C, de la plaque dorée WitMotion et de la LED d'état Cyan brillante.

### 7.3. Moteur 3 : Boussole Digitale Rotative (`compass_view.py`)
- **Transformation Polaire** : Conversion de l'angle de lacet (Yaw) en radians $\theta = \text{radians}(\text{Yaw})$.
- **Rotation de Cadran** : Inversion de rotation `cr.rotate(-\theta)` appliquée au contexte Cairo pour faire pivoter la rose des vents autour du centre $(c_x, c_y)$.
- **Graduations 360°** : Boucle de dessin générant les tirets majeurs (tous les $30^\circ$) et mineurs (tous les $5^\circ$) et affichant les points cardinaux (N, E, S, W).

---

## 8. Guide d'Extension & Tutoriels de Développement

### Tutoriel 1 : Ajouter un Nouveau Composant Graphique
Pour ajouter une nouvelle vue dans l'interface :
1. Créez un fichier `src/ui/my_view.py` sous-classant `Gtk.Box` ou `Gtk.ScrolledWindow`.
2. Implémentez la méthode `set_data(self, data: SensorData)`.
3. Dans `src/ui/window.py` :
   - Importez `MyView`.
   - Instanciez `self.my_view = MyView()`.
   - Ajoutez la page dans `self.view_stack` :
     ```python
     page = self.view_stack.add_titled(self.my_view, "my_page", "Ma Vue")
     page.set_icon_name("star-symbolic")
     ```

---

## 9. Guide de Dépannage, Logs & Diagnostique

### Emplacements des Fichiers de Logs
- **Fichier Log Système** : `~/.local/share/wt9011dcl-gnome/app.log`
- **Fichier Log Projet** : `/home/pierre/Projets/wt9011dcl-gnome/app.log`

### Commandes Utiles de Diagnostic Shell
```bash
# Vérifier la compilation Python sans erreurs
python3 -m py_compile main.py src/*.py src/ui/*.py

# Lancer l'application avec affichage direct des logs en console
PYTHONUNBUFFERED=1 python3 main.py

# Consulter les 50 dernières lignes de logs
tail -n 50 ~/.local/share/wt9011dcl-gnome/app.log
```

---

## 10. Architecture Mode Coach Équin (Acquisition sans perte, DSP NumPy, SQLite & ESP32)

### 10.1. Abstraction `TelemetrySource` & Enregistreur Asynchrone
- **`src/telemetry_source.py`** unifie `BLEManager`, `ESP32UDPSource` et `CSVReplaySource` autour de callbacks sans perte émettant `SensorData`.
- **`src/protocol.py`** positionne `is_imu_frame = True` uniquement sur les trames IMU primaires (`0x61`, `0x51`, `0x52`) et `False` sur les réponses de registres `0x71`, évitant tout doublon dans le pipeline DSP et le CSV.
- **`src/recorder.py`** découple l'ingestion (`add_sample` via `queue.Queue.put_nowait`) de l'écriture disque sur un thread dédié (`csv-recorder-writer`), évitant de bloquer la boucle BLE/UDP lors des `flush()`.

### 10.2. Protocole UDP ESP32 (`src/esp32_udp_source.py` & `firmware/esp32_relay/`)
- **Découverte unicast** : le PC envoie `b"WTHB"` toutes les 2 s sur `192.168.4.1:5555` ; l'ESP32 enregistre le pair (timeout 10 s).
- **En-tête binaire 19 octets** (`struct '<2sHIQbBB'`) : `magic ('WT')`, `boot_id (uint16)`, `seq (uint32)`, `esp_ts_us (uint64)`, `rssi (int8)`, `frame_count (1..3)`, `frame_len (20)`, suivi de `frame_count * 20` octets `0x61` (plus ancien en premier) pour récupérer les micro-pertes Wi-Fi sans blocage TCP.
- **Compilation firmware** : copier `firmware/esp32_relay/include/secrets.h.example` vers `secrets.h`, puis lancer `cd firmware/esp32_relay && pio run`.

### 10.3. Pipeline DSP Équin (`src/equine/`) & SQLite (`src/storage/horse_store.py`)
- **`models.py`** : énumérations, `AnatomicalSample`, `DSPConfig` (tous seuils configurables), `LocomotionSnapshot`, `SessionSummary`.
- **`dsp.py`** : biquads Butterworth d'ordre 2 en NumPy pur (adaptés à $f_s$ mesuré), `SignalQualityMonitor`, `MountingCalibrator` (repère `+X` avant, détection glissement `> 7°` + adaptation lente bornée), `TrackSegmenter`, `GaitClassifier`, `CanterLeadDetector` (+ contre-galop) et `SymmetryAnalyzer` (atténuation trot enlevé sur 2 diagonaux, plancher $\sigma_{\min} = 0{,}03$).
- **`engine.py`** : `EquineLocomotionEngine` sur thread dédié (`queue.Queue(maxsize=512)`), émettant vers `CoachView` à 8 Hz.
- **`horse_store.py`** : 2 tables SQLite (`horses`, `sessions`, `ON DELETE CASCADE`, `PRAGMA user_version = 1`) dans `~/.local/share/wt9011dcl-gnome/equine.db`. Les séances en alerte ou avec glissement sont automatiquement exclues de la référence (`valid_for_baseline = 0`).

### 10.4. Exécution des Tests
```bash
python3 -m compileall -q main.py src tests
python3 -m unittest discover -s tests -p "test_*.py" -v
```
