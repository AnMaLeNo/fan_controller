# 🔌 Carte porteuse — Fan Controller

PCB 2 couches de **80 × 30 mm** qui interconnecte trois modules du commerce pour piloter un ventilateur PC 4 broches, sans aucun composant CMS à souder :

```
USB-C PD (12 V) ──► VBUS ──┬──► Ventilateur (V+ / GND)
                           └──► Buck 5-30V→3,3V ──► ESP-01S (WiFi/MQTT)
```

![Vue de dessus](docs/pcb_top.svg)

## Nomenclature (BOM)

| Réf. | Composant | Empreinte |
|---|---|---|
| U1 | Module trigger USB-C PD/QC (30 × 20 mm), réglé sur **12 V** via ses DIP | 2 trous Ø1,5 mm |
| U2 | Module buck DC-DC 5-30 V → 3,3 V type Mini-560 (17,7 × 12,5 mm) | 4 trous Ø1,5 mm |
| U3 | ESP-01S + **support femelle 2×4 pas 2,54 mm** (ou 2 barrettes 1×4) | 8 trous Ø1,0 mm |
| J1 | 4 pastilles Ø3 mm (perçage 1,3 mm) pour les fils du ventilateur | — |
| H1-H2 | Trous de fixation M3 (Ø3,2 mm, non métallisés) | — |
| — | Chutes de fil rigide ou queues de résistances pour monter U1/U2 | — |

## Câblage réalisé par la carte

| Signal | De | Vers | Remarque |
|---|---|---|---|
| VBUS (12 V) | U1 `VCC` | U2 `IN+`, J1 `V+` | piste 1,0 mm |
| GND | U1 `GND` | U2 `IN-`/`OUT-`, U3 `GND`, J1 `GND` | + plan de masse face arrière |
| +3V3 | U2 `OUT+` | U3 `VCC` **et** `CH_PD` | CH_PD forcé haut = module activé |
| FAN_PWM | U3 `GPIO2` | J1 `PWM` | PWM 25 kHz (env `esp01s`) |
| FAN_TACH | J1 `TACH` | U3 `RX`/GPIO3 | pull-up interne (`INPUT_PULLUP`) |

`GPIO0`, `RST` et `TX` restent libres : l'ESP-01S embarque déjà des pull-ups 12 kΩ sur GPIO0/RST/CH_PD, le démarrage est donc sain sans composant externe.

Brochage du support U3 (vu de dessus, antenne vers le haut de la carte) :

```
   rangée intérieure :  GND   GPIO2  GPIO0  RX
   rangée côté bord  :  TX    CH_PD  RST    VCC
```

## Assemblage (dans l'ordre)

1. **Avant toute soudure** : régler les DIP du trigger PD sur **12 V**, le brancher seul sur un chargeur PD et vérifier la tension au multimètre.
2. ⚠️ **Vérifier la sérigraphie `VCC`/`GND` de ton exemplaire de trigger** : sur la carte porteuse, avec l'USB-C à gauche, le trou du **haut est GND** et celui du **bas est VCC** (déduit de la photo du module — en cas d'inversion sur ton exemplaire, croiser les deux fils de liaison plutôt que de souder le module à plat).
3. Souder U2 (buck) avec des queues de composants : `IN-`/`IN+` côté trigger, `OUT-`/`OUT+` côté ESP. Brancher le chargeur et **vérifier 3,3 V en sortie** avant d'aller plus loin.
4. Souder U1 (trigger) : le connecteur USB-C affleure le bord gauche ; la zone marquée `USB-C` sur la sérigraphie doit rester libre en dessous (prévoir une cale mousse/adhésif sous l'extrémité gauche du module, qui n'est tenu que par 2 pattes à droite).
5. Souder le support 2×4 de U3 (détrompage : suivre les étiquettes de sérigraphie, antenne vers le bord haut, qui déborde de la carte — c'est voulu, meilleur WiFi).
6. Souder les 4 fils du ventilateur sur J1. Ventilateur PC 4 fils standard : noir = GND, jaune = V+ (12 V), vert = TACH, bleu = PWM.
7. Enficher l'ESP-01S flashé (env `esp01s`).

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
