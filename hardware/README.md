# 🔌 Carte porteuse — Fan Controller

PCB 2 couches de **98,5 × 20 mm** (largeur limitée à 20 mm) qui interconnecte trois modules du commerce pour piloter un ventilateur PC 4 broches, sans aucun composant CMS à souder. De gauche à droite : USB-C, buck, ESP-01S, et **l'embase ventilateur tout au bout de la carte**, à l'opposé de l'USB-C — le connecteur du ventilateur se branche en bout de carte, rien ne le gêne et le levier du clip donne sur l'extrémité.

```
USB-C PD (12 V) ──► VBUS ──┬──► Embase ventilateur (broche 2, bout de carte)
                           └──► Buck 5-30V→3,3V ──► ESP-01S (WiFi/MQTT)
```

![Vue de dessus](docs/pcb_top.svg)

L'ESP-01S est monté **à plat** sur son support, antenne vers la droite : rien ne déborde du contour, et une **zone interdite de cuivre** (les deux faces) est réservée sous l'antenne pour ne pas dégrader le WiFi. Les liaisons vers l'embase contournent cette zone par les bandes nord (PWM) et sud (+12 V, tachymètre) de la carte.

## Nomenclature (BOM)

| Réf. | Composant | Empreinte |
|---|---|---|
| U1 | Module trigger USB-C PD/QC (30 × 20 mm), réglé sur **12 V** via ses DIP | 2 trous Ø1,5 mm |
| U2 | Module buck DC-DC 5-30 V → 3,3 V type Mini-560 (17,7 × 12,5 mm) | 4 trous Ø1,5 mm |
| U3 | ESP-01S + **support femelle 2×4 pas 2,54 mm** (ou 2 barrettes 1×4) | 8 trous Ø1,0 mm |
| J1 | **Embase ventilateur 4 broches** (Molex 47053, KK 2,54, Foxconn HF27040…) **ou simple barrette mâle 1×4 pas 2,54 mm**, en bout de carte | empreinte officielle KiCad `FanPinHeader_1x04` |
| H1 | Trou de fixation M3 (Ø3,2 mm, non métallisé), au centre de la carte | — |
| R1 | **Optionnel** : résistance 10 kΩ axiale (pull-up tachy externe) — ne la monter que si les RPM sont instables | 2 trous Ø0,9 mm, pas 7,62 mm |
| — | Chutes de fil rigide ou queues de résistances pour monter U1/U2 | — |

## Connecteur ventilateur (J1) — standard Intel 4 fils

Brochage conforme à la spécification Intel « 4-Wire PWM Controlled Fans » (celui de toutes les cartes mères) — le connecteur du ventilateur se **clipse directement** :

| Broche | Signal | Couleur du fil |
|---|---|---|
| 1 (repère sérigraphié) | GND | noir |
| 2 | +12 V (VBUS) | jaune |
| 3 | Tachymètre | vert |
| 4 | PWM 25 kHz | bleu |

- Avec une **vraie embase à détrompeur** (mur plastique côté extrémité de la carte) : impossible de se tromper de sens, et le levier du clip se manœuvre depuis le bout de la carte.
- Avec une **simple barrette mâle** : le connecteur du ventilateur s'enfiche aussi, mais dans les deux sens — orienter le fil **noir** (GND) vers le repère sérigraphié « 1 », côté bord bas de la carte.
- L'empreinte comporte un petit trou supplémentaire Ø1,1 mm : c'est l'ergot de centrage des embases Molex — inutilisé avec une barrette nue.

## Câblage réalisé par la carte

| Signal | De | Vers | Remarque |
|---|---|---|---|
| VBUS (12 V) | U1 `VCC` | U2 `IN+`, J1 broche 2 | piste 1,0 mm |
| GND | U1 `GND` | U2 `IN-`/`OUT-`, U3 `GND`, J1 broche 1 | + plan de masse face arrière |
| +3V3 | U2 `OUT+` | U3 `VCC` **et** `CH_PD` | CH_PD forcé haut = module activé |
| FAN_PWM | U3 `GPIO2` | J1 broche 4 | bande nord de la carte |
| FAN_TACH | J1 broche 3 | U3 `RX`/GPIO3 | bande sud ; pull-up interne (`INPUT_PULLUP`) |

`GPIO0`, `RST` et `TX` restent libres : l'ESP-01S embarque déjà des pull-ups 12 kΩ sur GPIO0/RST/CH_PD, le démarrage est donc sain sans composant externe.

**R1 (optionnel)** : le tachymètre est en collecteur ouvert et s'appuie par défaut sur le pull-up interne de l'ESP (~30-50 kΩ, activé par le firmware). Si les RPM lus sont instables ou à zéro (câble très long, ventilateur capricieux), souder une 10 kΩ axiale sur l'emplacement `R1` sérigraphié entre le buck et le support ESP : elle relie `FAN_TACH` au 3,3 V. Dans tous les autres cas, laisser l'emplacement vide.

Brochage du support U3 (vu de dessus, **antenne vers la droite**) — la sérigraphie rappelle chaque rangée au format `colonne ouest / colonne est` :

```
   rangée haute  :  TX   | GND
   rangée 2      :  CH_PD| GPIO2
   rangée 3      :  RST  | GPIO0
   rangée basse  :  VCC  | RX
```

## Assemblage (dans l'ordre)

1. **Avant toute soudure** : régler les DIP du trigger PD sur **12 V**, le brancher seul sur un chargeur PD et vérifier la tension au multimètre.
2. ⚠️ **Vérifier la sérigraphie `VCC`/`GND` de ton exemplaire de trigger** : sur la carte porteuse, avec l'USB-C à gauche, le trou du **haut est GND** et celui du **bas est VCC** (déduit de la photo du module — en cas d'inversion sur ton exemplaire, croiser les deux fils de liaison plutôt que de souder le module à plat).
3. Souder U2 (buck) avec des queues de composants : `IN-`/`IN+` côté trigger, `OUT-`/`OUT+` côté ESP. Brancher le chargeur et **vérifier 3,3 V en sortie** avant d'aller plus loin.
4. Souder J1 (embase ventilateur ou barrette 1×4) en bout de carte. Avec l'embase Molex : le mur de détrompage se place côté extrémité (est), l'ergot tombe dans le trou Ø1,1 mm.
5. Souder U1 (trigger) : le connecteur USB-C affleure le bord gauche ; la zone marquée `USB-C` doit rester libre en dessous (prévoir une cale mousse sous l'extrémité gauche du module, tenu par 2 pattes seulement).
6. Souder le support 2×4 de U3 (suivre les étiquettes ; l'ESP-01S se couche **antenne vers la droite**, au-dessus de la zone `ANT` sans cuivre).
7. Enficher l'ESP-01S flashé (env `esp01s`), clipser le ventilateur sur J1.

## Flash du firmware

L'ESP-01S se flashe **hors carte** (sur un programmeur USB type CH340-ESP01) :

```bash
cd esp8266
pio run -e esp01s -t upload
```

L'environnement `esp01s` de `platformio.ini` fixe `PIN_PWM_VENTILATEUR=2`, `PIN_TACHYMETRE=3` et active le pull-up interne du tachymètre.

## Comportements à connaître

- **Au branchement**, le ventilateur peut frétiller ~0,5 s : GPIO2 sert de sortie de log au boot de la ROM ESP8266. Sans incidence.
- **La LED bleue de l'ESP-01S est sur GPIO2** (active à l'état bas) : elle brille d'autant plus que le PWM est faible — indicateur gratuit de la consigne.
- **L'entrée série (RX) est sacrifiée** au profit du tachymètre : les logs restent lisibles sur TX, mais on ne peut plus taper vers l'ESP en série une fois le firmware en marche.
- Sur un chargeur USB-C **non-PD** (5 V) : l'ESP fonctionne, mais un ventilateur 12 V tournera au ralenti ou pas du tout.
- Le débranchement du connecteur ventilateur se fait en poussant le levier du clip **vers l'extrémité de la carte** — accès totalement dégagé.
- Perçages U1 : le diamètre des trous du module trigger n'était pas coté ; la carte prévoit Ø1,5 mm (adapter le fil de liaison en conséquence).

## Fichiers

| Fichier | Rôle |
|---|---|
| `fan_controller.kicad_pro/.kicad_sch/.kicad_pcb` | Projet KiCad complet (≥ 6.0) |
| `fan_controller.pretty/`, `fan_controller.kicad_sym` | Bibliothèques locales (empreintes/symboles) |
| `gerbers/`, `gerbers_fan_controller.zip` | Fabrication : Gerbers + perçage Excellon |
| `drc_report.txt` | Rapport DRC (0 violation, 0 pad non connecté) |
| `docs/pcb_top.svg`, `docs/pcb_copper.svg` | Rendus (assemblage / cuivre) |
| `generate_pcb.py` | Générateur : `python3 hardware/generate_pcb.py` régénère PCB, DRC, Gerbers et rendus |

Fabrication : 2 couches, 1,6 mm, finition au choix ; envoyer `gerbers_fan_controller.zip` tel quel (JLCPCB/PCBWay/Aisler…).
