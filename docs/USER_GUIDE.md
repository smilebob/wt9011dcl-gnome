# Guide Utilisateur Exhaustif — WT9011DCL GNOME Monitor & Mode Coach Équin

Ce manuel couvre l'installation, le montage matériel sur le cheval, l'utilisation quotidienne du **Mode Coach Équin**, les 7 vues techniques du capteur **WitMotion WT9011DCL-BT5.0**, la gestion des données et le dépannage.

---

## Table des Matières
1. [Présentation et Prérequis](#1-présentation-et-prérequis)
2. [Installation et Lancement](#2-installation-et-lancement)
3. [Montage du Capteur sur le Cheval](#3-montage-du-capteur-sur-le-cheval)
4. [Choisir et Configurer sa Source d'Acquisition](#4-choisir-et-configurer-sa-source-dacquisition)
5. [Guide Complet du Mode Coach Équin](#5-guide-complet-du-mode-coach-équin)
6. [Comprendre la Symétrie, la Référence 5 Séances et les Limites Physiques](#6-comprendre-la-symétrie-la-référence-5-séances-et-les-limites-physiques)
7. [Guide des 7 Vues Techniques et de l'Étalonnage Capteur](#7-guide-des-7-vues-techniques-et-de-létalonnage-capteur)
8. [Gestion des Fichiers, Sauvegarde et Confidentialité](#8-gestion-des-fichiers-sauvegarde-et-confidentialité)
9. [Dépannage et FAQ](#9-dépannage-et-faq)

---

## 1. Présentation et Prérequis

### Ce que fait l'application
`wt9011dcl-gnome` est une application Linux/GNOME native conçue pour deux usages complémentaires :
- **Mode Coach Équin** : suivi en temps réel de la locomotion d'un cheval depuis le bord de la carrière (allure, main courante, pied de galop, détection de contre-galop et surveillance longitudinale d'asymétrie par cheval).
- **Moniteur Télémétrique 9-axes** : visualisation technique des données brutes du WT9011DCL (accélération, gyroscope, angles d'Euler, magnétomètre, quaternions, vue 3D, boussole et enregistrement CSV).

### Prérequis matériels
- **Ordinateur Linux (GNOME)** avec Bluetooth Low Energy (BLE 4.2/5.0) et/ou Wi-Fi.
- **Capteur WitMotion WT9011DCL-BT5.0** chargé (autonomie typique 8–10 h).
- *(Recommandé pour carrière 20×40 ou 20×60 m)* **Relais matériel ESP32-S3** (ou ESP32-C3) alimenté sur batterie USB / LiPo, flashé avec le firmware `firmware/esp32_relay/`.

### Prérequis logiciels (Debian / Ubuntu)
```bash
sudo apt install python3 python3-gi python3-gi-cairo gir1.2-gtk-4.0 gir1.2-adw-1 python3-numpy python3-bleak
```

---

## 2. Installation et Lancement

### Lancement depuis le terminal
```bash
cd /home/pierre/Projets/wt9011dcl-gnome
python3 main.py
```

### Lancement depuis le menu GNOME
Copiez le lanceur [org.gnome.WT9011DCLMonitor.desktop](../org.gnome.WT9011DCLMonitor.desktop) dans `~/.local/share/applications/` puis lancez **WT9011DCL Moniteur Bluetooth** depuis la recherche GNOME.

Au démarrage, l'application s'ouvre sur l'onglet **Tableau de Bord**. Pour basculer sur le suivi équestre, cliquez sur l'onglet **Mode Coach** dans la barre supérieure (ou via le menu `☰` → **Mode Coach Équin**).

---

## 3. Montage du Capteur sur le Cheval

La qualité des mesures dépend directement de la fixation et de l'orientation du capteur.

### Emplacement recommandé : la sangle, au niveau du sternum
Fixez le WT9011DCL **au centre de la sangle, sous le sternum** (dans une pochette néoprène ou un support rigide sanglé contre la sangle) :
- Proche du centre de masse du cheval : signal vertical propre pour les allures et la symétrie du tronc.
- Zone stable et protégée des chocs (contrairement à la croupe ou aux membres).
- Non perturbé par les mouvements volontaires de la tête (contrairement à la têtière).

### Convention d'orientation obligatoire (`+X` vers l'avant)
Pour que la détection du **pied de galop** (`PIED_GAUCHE` vs `PIED_DROIT`) et le **signe de l'asymétrie** ne soient pas inversés :
- **Port USB-C / flèche `+X` du boîtier orienté vers le poitrail (vers l'avant du cheval)**.
- **Axe `+Y` vers la gauche du cheval**, **axe `+Z` vers le haut** (la calibration à l'arrêt compense automatiquement l'inclinaison de la sangle, mais pas un retournement avant/arrière de 180°).

### Bonnes pratiques de fixation
- Serrez la pochette pour éviter tout battement propre du boîtier sur la sangle.
- Protégez le boîtier de la sueur et du sable (pochette étanche ou film fin).
- Placez toujours le capteur au même endroit d'une séance à l'autre pour maximiser la comparabilité historique.

---

## 4. Choisir et Configurer sa Source d'Acquisition

Le Mode Coach propose 4 sources interchangeables dans le menu déroulant **Source** :

### 4.1. BLE direct PC (courte portée : longe, rond de longe, petit manège)
- **Portée pratique** : 10 à 25 m en vue directe (atténuée lorsque le corps du cheval masque le capteur).
- **Mise en route** :
  1. Ouvrez l'onglet **Bluetooth BLE** et désactivez le mode simulation si actif.
  2. Cliquez sur **Rechercher** puis connectez-vous au périphérique `WT9011DCL` (ou `WIT...`).
  3. Revenez dans **Mode Coach** et sélectionnez **BLE direct PC**.

### 4.2. Relais matériel ESP32 (UDP 5555) — recommandé en carrière 20×60 m
Le relais **ESP32-S3** (recommandé) ou **ESP32-C3** est porté sur la sangle ou dans une poche du cavalier (à < 2 m du capteur BLE) et retransmet le flux en Wi-Fi UDP vers le PC du coach au bord de la carrière.

#### Configurer un ESP32 neuf sans terminal (pas-à-pas illustré)

Aucune ligne de commande ni installation d'outil de compilation n'est nécessaire : l'application embarque un **assistant guidé en 5 étapes**.

```mermaid
flowchart LR
    S1["1. Brancher ESP32 en USB"] --> S2["2. Détection auto S3/C3\n& état vierge / configuré"]
    S2 --> S3["3. Téléchargement SHA-256\n& Flash automatique"]
    S3 --> S4["4. Connexion Wi-Fi\nWT9011-Relay-XXXX"]
    S4 --> S5["5. Sonde UDP WTOK\nRelais prêt !"]
```

##### Checklist matérielle avant de commencer
- **Câble USB de données** : utilisez un câble capable de transférer des données (beaucoup de câbles USB-C de chargeur ne transportent que l'alimentation et ne font apparaître aucun port série).
- **Port USB-C sur ESP32-S3** : certaines cartes DevKitC ont **deux ports USB-C** :
  ```text
  ┌──────────────────────────┐
  │     ESP32-S3 DevKitC     │
  │   [BOOT]          [RST]  │
  │                          │
  │  [USB]          [UART]   │  ← Utilisez "USB" (ou "UART/COM")
  └──────────────────────────┘
  ```
- **Connexion Internet** : requise uniquement la première fois pour télécharger le firmware précompilé depuis GitHub Releases (vérifié par empreinte SHA-256 puis mis en cache localement). Un fichier `.bin` local peut aussi être sélectionné hors-ligne.

##### Les 5 étapes dans l'application
1. **Ouvrir l'assistant** :
   - Depuis le menu `☰` → **Configurer un relais ESP32...**, ou
   - Depuis **Mode Coach** (en choisissant la source **Relais ESP32 (UDP 5555)** → bouton **Configurer ESP32...**), ou
   - Depuis l'onglet **Aide & Guide** → **Lancer l'assistant ESP32**.
2. **Étape 1 — Branchement USB & autorisation** :
   - Branchez votre ESP32 en USB puis cliquez sur **Actualiser**. Le nouveau port apparaît marqué `[NOUVEAU]` (`/dev/ttyACM0` ou `/dev/ttyUSB0`).
   - Si l'application affiche le bouton **Autoriser le port USB (1 seul mot de passe)**, cliquez dessus et saisissez votre mot de passe système une seule fois : cela installe la règle Linux `udev` (accès port série + exclusion `ModemManager`).
3. **Étape 2 — Détection automatique** :
   - L'assistant identifie automatiquement le modèle (**ESP32-S3** ou **ESP32-C3**) et vérifie si la carte est vierge ou déjà configurée :
     - **Carte vierge** : sélectionne automatiquement la **première installation** (firmware complet + nom Wi-Fi unique `WT9011-Relay-XXXX` + mot de passe aléatoire sécurisé).
     - **Carte déjà configurée** : sélectionne automatiquement la **mise à jour sans effacer le Wi-Fi** (votre mot de passe existant est conservé). Un bouton secondaire **Réinitialiser le Wi-Fi** permet si besoin de régénérer un nouveau mot de passe.
4. **Étape 3 — Programmation (Flash)** :
   - Ne débranchez pas le câble USB pendant la barre de progression.
   - *Si la connexion au bootloader bloque* : maintenez **BOOT** enfoncé, appuyez brièvement sur **RST**, relâchez **BOOT**, puis cliquez sur **Réessayer**.
5. **Étapes 4 & 5 — Connexion Wi-Fi & vérification « Relais prêt ! »** :
   - L'ESP32 redémarre et crée son réseau Wi-Fi `WT9011-Relay-XXXX`. L'assistant configure NetworkManager automatiquement (sans couper votre accès Internet filaire) et affiche le SSID/mot de passe copiables lors d'une première installation.
   - L'étape 5 envoie une sonde UDP (`WTHB` → `WTOK`) et affiche **Relais prêt !**.

##### Dépannage visuel rapide de l'assistant
| Situation | Action à effectuer |
| :--- | :--- |
| **Aucun port série n'apparaît** | Changez de câble USB (câble charge-only) ou essayez l'autre port USB-C de l'ESP32-S3. |
| **Port occupé (`ModemManager`) ou accès refusé** | Cliquez sur **Autoriser le port USB** à l'étape 1, puis débranchez et rebranchez la carte. |
| **Le flash ne démarre pas** | Maintenez **BOOT**, appuyez 1 seconde sur **RST**, relâchez **BOOT**, puis relancez. |
| **Le Wi-Fi `WT9011-Relay-XXXX` n'apparaît pas** | Appuyez brièvement sur **RST** (ou débranchez/rebranchez l'USB) puis cliquez sur **Réessayer le Wi-Fi**. |

> **Mode avancé (ligne de commande, optionnel)** : les utilisateurs avancés disposent exactement du même moteur en terminal via :
> ```bash
> python3 -m src.esp32_setup --help
> # Installation ou mise à jour auto-détectée :
> python3 -m src.esp32_setup
> # Installation règle udev seule / test sonde UDP seul :
> python3 -m src.esp32_setup --install-udev
> python3 -m src.esp32_setup --probe-only
> # Mode hors-ligne avec binaire local :
> python3 -m src.esp32_setup --mode setup --bin ~/esp32-s3-merged.bin
> ```

#### Utilisation en séance
1. Allumez le capteur WT9011DCL et alimentez l'ESP32 (batterie USB / powerbank).
2. Connectez le PC au Wi-Fi `WT9011-Relay-XXXX`.
3. Dans **Mode Coach**, choisissez **Relais ESP32 (UDP 5555)** et démarrez la séance : le PC s'enregistre automatiquement auprès de l'ESP32 (paquet `WTHB`).

### 4.3. Simulateur hors-ligne
Génère un flux synthétique à 50 Hz pour tester l'interface, les courbes et l'enregistrement CSV sans aucun matériel connecté.

### 4.4. Relecture CSV
Permet de relire une séance enregistrée précédemment (bouton **Choisir CSV...**) à travers le même moteur d'analyse équine.

---

## 5. Guide Complet du Mode Coach Équin

### Étape 1 — Créer ou sélectionner un profil cheval
- Cliquez sur **+ Profil** pour créer une fiche cheval (nom unique + notes optionnelles : discipline, race, particularités).
- Chaque cheval dispose de son propre historique de séances et de sa propre référence statistique dans la base locale.

### Étape 2 — Démarrer la séance et calibrer (3 secondes à l'arrêt)
1. Sélectionnez le cheval et la source.
2. Cliquez sur **Démarrer séance** : l'enregistrement CSV brut démarre automatiquement en arrière-plan (dans `~/.local/share/wt9011dcl-gnome/sessions/<id_cheval>/`).
3. Demandez au cavalier un arrêt complet de **3 secondes**, puis cliquez sur **Calibrer (3 s)**.
4. Lorsque l'indicateur passe à **Calibré (+X avant)**, le travail peut commencer. *(Si le cheval bouge pendant les 3 s, la calibration est automatiquement rejetée : recommencez à l'arrêt.)*

### Étape 3 — Lire les cartes en temps réel (lisible à 2 m)
- **ALLURE** : affiche `ARRET`, `PAS`, `TROT`, `GALOP` ou `INCONNU`. Un délai de 1 à 2 s lors d'une transition d'allure est normal (stabilisation par fenêtre glissante).
- **PISTE & PIED DE GALOP** :
  - Indique `LIGNE DROITE`, `PISTE À GAUCHE` ou `PISTE À DROITE` (calculé depuis le gyroscope en lacet).
  - Au galop établi (> 1,5 s), affiche `PIED_GAUCHE` ou `PIED_DROIT` accompagné d'un pourcentage de confiance.
  - Si le pied détecté est opposé au sens de la piste avec une confiance ≥ 75 %, le bandeau rouge **CONTRE-GALOP DÉTECTÉ** s'affiche en haut de l'écran.
- **SYMÉTRIE VS HISTORIQUE** :
  - Tant que le cheval a moins de 5 séances valides : **APPRENTISSAGE RÉFÉRENCE (X/5)**.
  - À partir de 5 séances valides :
    - Vert **SYMÉTRIE NORMALE** ($z < 1{,}5\sigma$).
    - Orange **SURVEILLANCE ASYMÉTRIE** ($1{,}5\sigma \le z \le 2{,}0\sigma$).
    - Rouge **ALERTE DÉRIVE D'ASYMÉTRIE** ($z > 2{,}0\sigma$ sur au moins 3 segments valides consécutifs).
- **Barre d'état signal (bas de fenêtre)** :
  - `Fréquence (Hz)` et `Perte (%)`.
  - **SIGNAL OK** (vert) : flux exploitable ($\ge 35\text{ Hz}$ et perte $\le 3\,\%$).
  - **SIGNAL DÉGRADÉ** (rouge) : fréquence trop basse ou perte de paquets > 3 % — les alertes d'asymétrie sont gelées pour éviter les faux positifs.
  - **GLISSEMENT SANGLE** (orange) : la sangle a pivoté de plus de $7^\circ$ par rapport à la calibration initiale — la détection d'allure continue grâce à une adaptation lente, mais les alertes d'asymétrie sont suspendues et la séance ne sera pas ajoutée à la référence.
  - **Biais diagonal non isolé** (orange) : un seul diagonal / une seule main a été observé(e) au trot en ligne droite ; changez de main ou de diagonal pour isoler le biais du trot enlevé.

### Étape 4 — Arrêter la séance
Cliquez sur **Arrêter séance**. Le fichier CSV est finalisé sur disque et le résumé de la séance est enregistré dans SQLite (un toast indique le nombre de foulées analysées et si la séance a été retenue pour la référence).

---

## 6. Comprendre la Symétrie, la Référence 5 Séances et les Limites Physiques

### Critères d'une « séance valide » pour la référence
Pour éviter qu'une mauvaise séance ne fausse l'historique du cheval, une séance n'est comptabilisée dans la référence (`valid_for_baseline = 1`) que si **toutes** ces conditions sont réunies :
1. Au moins **12 foulées** au trot en ligne droite analysées.
2. Les **deux mains / deux diagonaux** ont été travaillés (`diagonal_balanced`).
3. Aucun **glissement de sangle** détecté (`> 7°`).
4. Moins de **5 %** du temps en état `SIGNAL DÉGRADÉ`.
5. Aucune **alerte de dérive** déclenchée pendant la séance (empêche la dérive lente de contaminer la référence glissante des 10 dernières séances).

### Travail en longe
En longe, le cheval évolue en cercle continu (aucun segment en ligne droite) : le Mode Coach affiche bien l'allure, la main et le pied de galop, mais la séance est automatiquement exclue de la référence de symétrie en ligne droite.

### Trot enlevé
Au trot enlevé, le lever/asseoir du cavalier sur un diagonal crée une asymétrie verticale plus forte qu'une irrégularité légère du cheval. L'application atténue ce biais en moyennant les segments des deux diagonaux (sous hypothèse d'un effort cavalier comparable aux deux mains). Tant qu'un seul diagonal a été observé, l'alerte d'asymétrie reste bloquée.

### Limite médicale importante
Avec un seul capteur au sternum, cet outil est un **indicateur de coaching et de suivi longitudinal**. Il **ne constitue pas un diagnostic vétérinaire** et ne permet pas d'attribuer une asymétrie aux antérieurs plutôt qu'aux postérieurs. En cas d'alerte persistante, faites examiner le cheval par un vétérinaire.

---

## 7. Guide des 7 Vues Techniques et de l'Étalonnage Capteur

- **Tableau de Bord** : valeurs instantanées (Accélération + norme $\|A\|$, Gyroscope, Angles Euler, Magnétomètre, Température, Batterie).
- **Courbes 60FPS** : tracé vectoriel Cairo temps réel (fenêtre 5 s / 10 s / 30 s / 60 s, pause/reprise).
- **Vue 3D** : représentation isométrique temps réel du boîtier WT9011DCL.
- **Boussole** : rose des vents rotative basée sur le lacet (Yaw).
- **Bluetooth BLE** : scanner de périphériques, connexion/déconnexion et bascule du simulateur.
- **Enregistreur CSV** : enregistrement manuel vers un fichier CSV de votre choix (24 colonnes).
- **Aide & Guide** : rappel intégré des unités et repères.

### Étalonnage matériel du capteur (Menu `☰`)
- **Calibrer Accéléromètre (À plat)** : poser le capteur immobile sur une surface horizontale plane.
- **Calibrer Gyroscope (Zéro)** : maintenir le capteur parfaitement immobile.
- **Calibrer Magnétomètre (Boussole 3D)** : décrire des 8 dans l'air loin des masses métalliques.

---

## 8. Gestion des Fichiers, Sauvegarde et Confidentialité

Toutes les données restent **100 % locales** sur votre PC (aucune connexion Internet, aucun cloud) :
- **Base SQLite profils & séances** : `~/.local/share/wt9011dcl-gnome/equine.db`
- **Archives CSV brutes par cheval** : `~/.local/share/wt9011dcl-gnome/sessions/<id_cheval>/<YYYYMMDD_HHMMSS>.csv` (~15 Mo par heure à 50 Hz)
- **Journaux d'application** : `~/.local/share/wt9011dcl-gnome/app.log`

Pour sauvegarder tout votre historique, copiez simplement le dossier `~/.local/share/wt9011dcl-gnome/`.

---

## 9. Dépannage et FAQ

| Symptôme | Cause probable | Solution |
| :--- | :--- | :--- |
| **Capteur introuvable au scan BLE** | Bluetooth Linux désactivé, batterie capteur vide ou déjà connecté à un téléphone | Vérifiez `bluetoothctl power on`, fermez l'app WitMotion sur téléphone, rechargez le capteur. |
| **`SIGNAL DÉGRADÉ` en BLE direct** | Distance trop grande ou corps du cheval entre le capteur et le PC | Utilisez le relais matériel **ESP32-S3/C3** pour la carrière. |
| **Le PC se déconnecte du Wi-Fi `WT9011-Relay-XXXX`** | NetworkManager coupe les réseaux sans Internet | Relancez l'étape Wi-Fi de l'assistant ou exécutez `nmcli connection modify "WT9011-Relay-XXXX" ipv4.never-default yes`. |
| **Calibration 3 s échoue systématiquement** | Le cheval bouge ou piétine pendant les 3 s ($\text{std}(\|A\|) > 0{,}05\,g$) | Immobilisez complètement le cheval avant de cliquer sur **Calibrer (3 s)**. |
| **Pied de galop inversé (`GAUCHE` au lieu de `DROIT`)** | Capteur monté à l'envers sur la sangle | Vérifiez que le port USB-C / repère `+X` pointe bien **vers le poitrail (avant)**. |
| **Badge `Biais diagonal non isolé` persistant** | Une seule main / un seul diagonal travaillé au trot en ligne droite | Changez de main et effectuez au moins 4 foulées de trot en ligne droite sur l'autre diagonal. |
| **La référence reste bloquée à `X/5`** | Séances en longe, < 12 foulées au trot en ligne droite, glissement de sangle ou signal dégradé | Vérifiez que la séance comporte des lignes droites au trot aux deux mains sans glissement de sangle. |
