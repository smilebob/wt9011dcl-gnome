"""
Detailed Online Help & Documentation View for WT9011DCL GNOME Application.
Provides comprehensive user guide, physical units documentation, mathematical formulas, Chapter 3.3 Axial Direction specifications, and calibration instructions.
"""

import gi
gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Gtk, Adw


class HelpView(Gtk.ScrolledWindow):
    def __init__(self):
        super().__init__()
        self.set_vexpand(True)
        self.set_hexpand(True)
        self.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        clamp = Adw.Clamp()
        clamp.set_maximum_size(950)
        self.set_child(clamp)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        box.set_margin_start(16)
        box.set_margin_end(16)
        box.set_margin_top(16)
        box.set_margin_bottom(16)
        clamp.set_child(box)

        self._build_ui(box)

    def _build_ui(self, main_box):
        # 1. Quick Start & Overview Card
        overview_group = Adw.PreferencesGroup()
        overview_group.set_title("📖 Prise en Main et Description du Système")
        overview_group.set_description(
            "Le Moniteur WT9011DCL est une application GNOME native conçue pour exploiter à 100% "
            "les capacités du module de mesure d'attitude inertiel 9-axes Bluetooth 5.0 WitMotion WT9011DCL."
        )

        row_start = Adw.ActionRow(
            title="Connexion Bluetooth et Mode Simulation",
            subtitle="Allez sur l'onglet 'Bluetooth BLE' pour rechercher et connecter votre capteur physique 'WT901BLE67'. En l'absence de capteur, basculez le commutateur Simulation pour générer un flux de test à 50 Hz."
        )
        row_start.add_prefix(Gtk.Image.new_from_icon_name("bluetooth-active-symbolic"))
        overview_group.add(row_start)
        main_box.append(overview_group)

        # 1b. ESP32 Relay Zero-CLI Onboarding Group
        esp32_group = Adw.PreferencesGroup()
        esp32_group.set_title("📡 Relais Wi-Fi ESP32-S3 / ESP32-C3 (Sans ligne de commande)")
        esp32_group.set_description(
            "Configurez ou mettez à jour une carte ESP32 vierge directement depuis l'application "
            "(détection automatique, téléchargement GitHub vérifié SHA-256, provisionnement Wi-Fi)."
        )

        row_wizard = Adw.ActionRow(
            title="Assistant de configuration ESP32",
            subtitle="Branchez la carte ESP32-S3 ou ESP32-C3 en USB et suivez les 5 étapes guidées. Guide détaillé : docs/USER_GUIDE.md."
        )
        row_wizard.add_prefix(Gtk.Image.new_from_icon_name("network-wireless-symbolic"))
        wizard_btn = Gtk.Button(label="Lancer l'assistant ESP32")
        wizard_btn.add_css_class("suggested-action")
        wizard_btn.set_valign(Gtk.Align.CENTER)
        wizard_btn.set_action_name("app.open_esp32_wizard")
        row_wizard.add_suffix(wizard_btn)
        esp32_group.add(row_wizard)
        main_box.append(esp32_group)

        # 2. Chapter 3.3 Datasheet Axial Direction & Right Hand Rule Card
        axial_group = Adw.PreferencesGroup()
        axial_group.set_title("📍 Chapitre 3.3 du Datasheet : Direction Axiale et Règle de la Main Droite")
        axial_group.set_description("Définition officielle des axes X, Y, Z et du sens de rotation (Right-Hand Rule)")

        row_ax_dir = Adw.ActionRow(
            title="Définition du Repère Direct 3D",
            subtitle="• Axe +X (Rouge) : Axe longitudinal s'étendant selon la longueur (32.5 mm) du boîtier vers la droite (Roulis / Roll).\n• Axe +Y (Vert) : Axe transversal s'étendant selon la largeur (23.5 mm) du boîtier vers l'avant (Tangage / Pitch).\n• Axe +Z (Bleu) : Axe vertical orthogonal sortant de la plaque supérieure (Lacet / Yaw).\n• Règle de la Main Droite : Le pouce pointe vers la direction positive de l'axe, la courbure des 4 doigts indique le sens de rotation positif autour de cet axe."
        )
        row_ax_dir.add_prefix(Gtk.Image.new_from_icon_name("view-cubes-symbolic"))
        axial_group.add(row_ax_dir)
        main_box.append(axial_group)

        # 3. Physical Units & Mathematics Specifications Card
        units_group = Adw.PreferencesGroup()
        units_group.set_title("📐 Unités Physiques et Échelles de Mesure")
        units_group.set_description("Spécifications et formules de décodage conformes au protocole officiel WitMotion v23-0608")

        # Accel Unit
        row_accel = Adw.ActionRow(
            title="Accéléromètre Triaxial (Ax, Ay, Az)",
            subtitle="Unités : g (Multiples de la pesanteur terrestre, 1.0g ≈ 9.81 m/s²)\nPlage : ±16g | Résolution : 0.5 mg/LSB (2048 LSB/g)\nNote : Mesure l'accéléromètre brute incluant le vecteur de gravité terrestre (1.000g à l'arrêt)."
        )
        row_accel.add_prefix(Gtk.Image.new_from_icon_name("speedometer-symbolic"))
        units_group.add(row_accel)

        # Gyro Unit
        row_gyro = Adw.ActionRow(
            title="Gyromètre Triaxial (Gx, Gy, Gz)",
            subtitle="Unités : °/s (Degrés par seconde)\nPlage : ±2000 °/s | Résolution : 0.061 °/s/LSB (16.384 LSB/°/s)\nMesure la vitesse de rotation angulaire instantanée autour des axes X, Y, Z."
        )
        row_gyro.add_prefix(Gtk.Image.new_from_icon_name("utilities-system-monitor-symbolic"))
        units_group.add(row_gyro)

        # Angles Unit
        row_angles = Adw.ActionRow(
            title="Angles d'Orientation d'Euler (Roll, Pitch, Yaw)",
            subtitle="Unités : ° (Degrés)\nPlages : Roulis (Roll X) ±180°, Tangage (Pitch Y) ±90°, Lacet (Yaw Z) ±180°\nRésolution : 0.0055 °/LSB. Solution d'attitude fusionnée par filtre de Kalman dynamique."
        )
        row_angles.add_prefix(Gtk.Image.new_from_icon_name("view-cubes-symbolic"))
        units_group.add(row_angles)

        # Magnetometer Unit
        row_mag = Adw.ActionRow(
            title="Champ Magnétique (Hx, Hy, Hz) et Intensité ||H||",
            subtitle="Unités : µT (Micro-Tesla)\nRésolution : 150 LSB/µT | Norme : ||H|| = √(Hx² + Hy² + Hz²)\nChamp géomagnétique terrestre typique : ~45 à 60 µT."
        )
        row_mag.add_prefix(Gtk.Image.new_from_icon_name("compass-symbolic"))
        units_group.add(row_mag)

        # Quaternions Unit
        row_quat = Adw.ActionRow(
            title="Quaternions d'Orientation (Q0, Q1, Q2, Q3)",
            subtitle="Unités : Sans dimension (Normalisés 0.0 à 1.0)\nReprésentation mathématique 4D de l'orientation sans singularité de blocage du cardan (Gimbal Lock)."
        )
        row_quat.add_prefix(Gtk.Image.new_from_icon_name("emblem-system-symbolic"))
        units_group.add(row_quat)

        # Environment & Battery
        row_env = Adw.ActionRow(
            title="Température et Alimentation Batterie",
            subtitle="Température : °C (Degrés Celsius, précision 0.01°C)\nTension Batterie : Volts (V) et Pourcentage (%) (Plage de 3.42V à 4.13V pour 130mAh)."
        )
        row_env.add_prefix(Gtk.Image.new_from_icon_name("battery-good-symbolic"))
        units_group.add(row_env)

        main_box.append(units_group)

        # 4. Application Features Exploitation Guide Card
        features_group = Adw.PreferencesGroup()
        features_group.set_title("⚙️ Guide d'Exploitation à 100% des Fonctionnalités")

        row_dash = Adw.ActionRow(
            title="1. Tableau de Bord",
            subtitle="Affiche les jauges numériques en temps réel, les normes vectorielles ||A|| et ||H||, la température et le niveau de batterie."
        )
        features_group.add(row_dash)

        row_curves = Adw.ActionRow(
            title="2. Courbes Télémétriques (Moteur Cairo 60 FPS)",
            subtitle="Tracé graphique haute précision. Utilisez le menu déroulant pour filtrer par catégorie (Angles, Accélérations, Gyroscope, Magnétomètre, Température ou Vue Multi-courbes). Choisissez la fenêtre temporelle (5s à 60s), ou faites une Pause/Effacer à tout moment."
        )
        features_group.add(row_curves)

        row_3d = Adw.ActionRow(
            title="3. Visualisation 3D Conforme Datasheet",
            subtitle="Modèle 3D réaliste du module WT9011DCL (32.5 x 23.5 x 11.6 mm) avec port Type-C, interrupteur et repère triaxial tricolore (X Rouge, Y Vert, Z Bleu)."
        )
        features_group.add(row_3d)

        row_comp = Adw.ActionRow(
            title="4. Boussole Digitale Magnétique",
            subtitle="Rose des vents rotative graduée à 360° indiquant le cap par rapport au Nord magnétique avec le graphique du boîtier orienté en direct."
        )
        features_group.add(row_comp)

        row_rec = Adw.ActionRow(
            title="5. Enregistreur CSV",
            subtitle="Exportation de la télémétrie horodatée au format CSV pour analyse ultérieure (MATLAB, Python, Excel)."
        )
        features_group.add(row_rec)

        main_box.append(features_group)

        # 5. Calibration Procedures Card
        calib_group = Adw.PreferencesGroup()
        calib_group.set_title("⚡ Procédures d'Étalonnage Conformes WitMotion")
        calib_group.set_description("Accéléromètre et Gyroscope")

        row_c_accel = Adw.ActionRow(
            title="Étalonnage Accéléromètre (Gravité à plat)",
            subtitle="1. Posez le capteur parfaitement à plat sur une table horizontale (étiquette vers le haut).\n2. Ouvrez le menu de l'application (⋮) et cliquez sur '⚡ Calibrer Accéléromètre (A plat)'.\n3. L'application transmet la séquence officielle WitMotion (FF AA 68 B5 88 -> FF AA 01 01 00 -> FF AA 00 00 00).\n4. Attendez 3s : Az réindiquera +1.0000g et ||A|| = 1.0000g."
        )
        calib_group.add(row_c_accel)

        row_c_gyro = Adw.ActionRow(
            title="Remise à Zéro Gyroscope",
            subtitle="Invoquez '🔄 Calibrer Gyroscope (Zéro)' dans le menu pour réinitialiser la dérive de vitesse angulaire à l'arrêt."
        )
        calib_group.add(row_c_gyro)

        main_box.append(calib_group)
