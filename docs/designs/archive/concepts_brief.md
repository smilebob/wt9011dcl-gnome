# Suivi Temps Réel de la Locomotion Équine dans `wt9011dcl-gnome`

* **Author:** smilebob
* **Date:** 2026-12-22

## Overview

Étendre `wt9011dcl-gnome` pour permettre à un coach équestre de suivre en temps réel la locomotion de plusieurs chevaux sur son PC Linux/GNOME, à partir d'un seul capteur inertiel WitMotion WT9011DCL-BT5.0 fixé à la sangle (au niveau du sternum). L'acquisition supporte deux modes via une abstraction commune : **BLE direct avec le PC** (proximité / travail en longe ou petit espace) et **relais matériel ESP32-C3/S3** (pont BLE → Wi-Fi/UDP local porté sur la sangle ou le cavalier pour couvrir toute une carrière). L'application gère des profils par cheval et un historique des séances pour détecter l'allure (pas, trot, galop), la main courante (sens sur la piste et pied de galop) et les dérives d'asymétrie par rapport à la référence historique de chaque cheval, en séparant lignes droites et courbes après calibration du montage à l'arrêt.

## Analysis

### Objections et risques majeurs identifiés

1. **Perte de trames dans l'architecture actuelle (`src/ble_manager.py`)** :
   Le gestionnaire BLE actuel utilise un mécanisme de dispatch UI (`latest_sensor_data` + `GLib.idle_add`) qui écrase volontairement les trames intermédiaires lorsque la boucle GTK est occupée. Brancher le traitement du signal (segmentation des foulées, filtrage passe-bande, calcul d'asymétrie) sur ce callback produira des trous d'échantillonnage silencieux. Le pipeline DSP et l'enregistrement doivent impérativement consommer un tampon circulaire sans perte sur un thread dédié *avant* toute décimation pour l'affichage.

2. **Limites physiques d'un seul capteur au sternum face à la cible `< 5 %`** :
   - La cible `< 5 %` n'est pas définie de façon mesurable (précision par seconde, par foulée, répétabilité d'un indice d'asymétrie ?) et nécessite une vérité terrain (ex. vidéo synchronisée annotée par le coach).
   - Un seul capteur au sternum mesure bien le rythme de foulée et la symétrie verticale du tronc, mais ne permet pas d'attribuer une asymétrie aux antérieurs plutôt qu'aux postérieurs.
   - **Biais du trot enlevé** : un cavalier au trot enlevé sur un diagonal introduit une asymétrie d'accélération verticale nettement supérieure à une irrégularité locomotrice légère.
   - **Glissement de la sangle** : la sueur et les mouvements font pivoter la sangle en cours de séance. Une calibration statique à `t=0` devient fausse après 5 à 10° de rotation et génère de fausses alertes de déséquilibre.

3. **Confusion entre sens de la piste et pied de galop (« main courante »)** :
   Un cheval à piste à main gauche (lacet positif) peut être au contre-galop (pied droit) ou désuni. Déduire le pied de galop uniquement à partir du gyroscope en lacet échouera précisément quand le coach a besoin de repérer un faux galop. La détection réelle du pied de galop exige une analyse de phase entre accélération verticale, latérale et tangage/roulis.

4. **Complexité du relais Android et conditions RF en carrière** :
   Une application Android fiable en arrière-plan (BLE, service au premier plan, veille/Doze, reconnexion, découverte réseau) représente un second produit logiciel à maintenir. En carrière (20×60 m) ou manège métallique, le Wi-Fi local est souvent absent : il faut définir qui héberge le point d'accès, et numéroter/horodater chaque trame pour détecter les paquets perdus.

5. **Ergonomie coach en bord de piste** :
   L'interface actuelle (`Matplotlib` dans GTK4) est un oscilloscope d'ingénierie, illisible en plein soleil ou tout en regardant le cheval. Le rendu Matplotlib à 50–100 Hz est de plus coûteux en CPU.

### Contradictions inventives (TRIZ) et Résultat Final Idéal

- **Mobilité de la sangle vs repère anatomique fixe** → *Auto-alignement dynamique* : compléter la calibration à l'arrêt par une ré-estimation continue des axes sur les segments en ligne droite (gravité moyenne = axe vertical ; axe principal de propulsion = axe longitudinal) et afficher une alerte « glissement de sangle » plutôt qu'une fausse asymétrie.
- **Suivi temps réel vs yeux sur le cheval** → *Séparation des vues et substitution sensorielle* : une vue Coach très contrastée à lecture instantanée (allure, main, pied de galop, jauge d'asymétrie type feu tricolore + option d'alerte sonore en oreillette) séparée de la vue d'analyse post-séance.
- **Complexité du relais Android vs maintenance minimale** → *Abstraction `TelemetrySource`* : découpler la source de données (BLE direct, flux réseau UDP/WebSocket, relecture CSV) autour du protocole binaire WitMotion brut (`0x55 ...`) encapsulé avec un numéro de séquence et un horodatage. Le relais Android reste un simple tuyau d'octets sans aucune logique équine.

**Résultat Final Idéal** : Le coach fixe le capteur à la sangle, sélectionne le profil du cheval et démarre la séance. Dès les premières foulées, le système s'aligne, distingue lignes droites et courbes, affiche ou annonce l'allure, la main et le pied de galop, et n'alerte le coach que lorsqu'une dérive d'asymétrie dépasse la référence historique du cheval, tout en enregistrant les données brutes sans perte pour l'analyse après séance.

## Goals vs. Non-Goals

* **In-Scope Goals (Phase 1) :**
  * Abstraction `TelemetrySource` supportant trois sources interchangeables : (1) **BLE direct PC**, (2) **flux réseau UDP horodaté depuis un relais ESP32-C3/S3**, et (3) **relecture CSV/simulateur** — toutes alimentant un tampon DSP/enregistrement sans perte avant l'UI.
  * Profils multi-chevaux et stockage local des séances et références historiques (SQLite + fichiers bruts CSV).
  * Calibration à l'arrêt + indicateur de qualité du signal (fréquence réelle, taux de perte de paquets, détection de glissement de sangle).
  * Segmentation ligne droite / courbe gauche / courbe droite via le gyroscope en lacet.
  * Détection avec seuils ajustés par indicateur :
    * Allure (arrêt, pas, trot, galop) en régime établi : cible `< 5 %` d'erreur (hors transitions 1–2 s).
    * Sens de piste en courbe : cible `< 5 %` d'erreur.
    * Pied de galop (séparé du sens de piste, avec indice de confiance) : cible `< 10 %` en v1 (DSP classique), améliorable ensuite sur données brutes enregistrées.
    * Dérive d'asymétrie du tronc vs historique du cheval : alerte statistique (ex. écart > 2σ sur les segments en ligne droite au trot par rapport à la référence glissante du cheval).
  * Vue « Coach » dédiée, épurée et très contrastée, en complément des vues techniques existantes.
  * Firmware minimal de pont ESP32-C3/S3 (tuyau BLE → UDP local avec numéro de séquence et horodatage).

* **Out-of-Scope Non-Goals (Phase 1) :**
  * Application mobile Android (écartée au profit du relais ESP32 + BLE direct PC).
  * Diagnostic vétérinaire de boiterie ou attribution antérieur/postérieur (l'outil est un indicateur de coaching et de dérive longitudinale).
  * Fusion multi-capteurs (un seul capteur au sternum en v1, tout en gardant un schéma extensible).
  * Synchronisation cloud ou comptes utilisateurs.
  * Reconnaissance de figures de dressage ou de sauts d'obstacles.

## Alternatives Weighed

* **Relais BLE → PC : Pont matériel ESP32-C3/S3 + BLE direct PC (retenu) vs application Android vs dongle Bluetooth Class-1** :
  * *Application Android (rejetée par l'auteur)* : impose la maintenance d'un second produit logiciel (BLE Android, veille Doze, service premier plan) et la dépendance au téléphone du cavalier.
  * *ESP32-C3/S3 + BLE direct PC (retenu)* : le pont ESP32 (~8 €) est dédié et stable en UDP pour couvrir une carrière complète, tout en conservant le BLE direct PC pour les usages à courte portée sans matériel supplémentaire.
  * *Dongle BT Class-1 seul* : vulnérable au masquage par le corps du cheval en grande carrière.
* **Protocole réseau : UDP horodaté vs WebSocket (TCP)** :
  * *UDP* évite les blocages en tête de file sur un Wi-Fi de carrière bruité ; *WebSocket/TCP* garantit la livraison pour l'enregistrement. L'approche retenue à évaluer est UDP numéroté pour le temps réel avec détection de trous (ou tampon local sur le relais).
* **Algorithmes : Traitement du signal classique (DSP) vs Machine Learning (Random Forest / 1D-CNN)** :
  * Le *DSP classique* (filtrage passe-bande, autocorrélation, ratios de symétrie) est explicable et fonctionne sans jeu de données d'entraînement initial. L'enregistrement systématique des données brutes dès le jour 1 permettra d'entraîner un modèle ML ultérieurement si le DSP ne suffit pas pour tenir `< 5 %` sur le pied de galop.
* **Stockage historique : SQLite + fichiers bruts CSV vs arborescence JSON/CSV pure** :
  * *SQLite* simplifie le calcul des références historiques par cheval et par contexte (ex. 10 dernières séances au trot en ligne droite) tout en restant compatible avec `src/recorder.py`.

## Key Decisions & Staging for Next Steps

Décisions actées et points à préciser lors de `/egm-draft` :

1. **Transport (acté)** : Abstraction `TelemetrySource` supportant **BLE direct PC** et **relais ESP32-C3/S3 (BLE → UDP numéroté/horodaté)** + relecture CSV, avec tampon sans perte avant l'UI.
2. **Topologie Wi-Fi ESP32 (actée)** : L'ESP32 crée son propre point d'accès Wi-Fi (SoftAP) auquel le PC du coach se connecte directement, sans dépendre du réseau de l'écurie.
3. **Seuils de précision (actés)** : `< 5 %` sur allure (régime établi) et sens de piste en courbe ; `< 10 %` en v1 sur le pied de galop avec score de confiance ; alerte statistique (> 2σ vs référence glissante) pour la dérive d'asymétrie.
4. **Référence historique (actée)** : **5 séances** de référence par cheval avant activation de l'alerte de dérive (mode « Apprentissage référence X/5 » auparavant).
5. **Trot enlevé (acté avec réserve technique)** : Tenter de filtrer le biais du diagonal enlevé plutôt que d'imposer le trot assis. *Risque à traiter dans `/egm-draft`* : avec un seul capteur au sternum, si le cavalier reste sur le même diagonal, le biais cavalier et une asymétrie réelle du cheval sont mathématiquement confondus ; le filtre devra s'appuyer sur la comparaison entre les deux diagonaux (changement de diagonal / comparaison main gauche vs main droite) ou signaler quand le biais ne peut pas être isolé.
6. **À préciser dans `/egm-draft`** :
   - Fréquence d'échantillonnage cible sur le WT9011DCL (50 Hz vs 100 Hz) et activation des quaternions (`0x59`).
