# 🌀 Fan Controller (IoT)

![C++](https://img.shields.io/badge/C++-00599C?style=for-the-badge&logo=c%2B%2B&logoColor=white)
![Node.js](https://img.shields.io/badge/Node.js-43853D?style=for-the-badge&logo=node.js&logoColor=white)
![Fastify](https://img.shields.io/badge/Fastify-000000?style=for-the-badge&logo=fastify&logoColor=white)
![React](https://img.shields.io/badge/React-20232A?style=for-the-badge&logo=react&logoColor=61DAFB)
![Vite](https://img.shields.io/badge/Vite-646CFF?style=for-the-badge&logo=vite&logoColor=white)
![TypeScript](https://img.shields.io/badge/TypeScript-3178C6?style=for-the-badge&logo=typescript&logoColor=white)
![MQTT](https://img.shields.io/badge/MQTT-660066?style=for-the-badge&logo=mqtt&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-2496ED?style=for-the-badge&logo=docker&logoColor=white)

Contrôle à distance de la vitesse d'un ventilateur PWM 4 broches, avec retour tachymétrique (RPM) en temps réel. Même architecture et même stack que [pc-power-controller](https://github.com/AnMaLeNo/pc-power-controller) : interface web → API REST → broker MQTT → ESP8266.

## Description

L'interface web fixe une consigne de vitesse (0-100 %) via un curseur ou des presets. L'API la publie sur MQTT (message **retenu** : l'ESP retrouve sa consigne après un redémarrage), l'ESP8266 pilote le ventilateur en PWM 25 kHz et republie chaque seconde la télémétrie (consigne appliquée + RPM mesurés au tachymètre), affichée en direct dans l'interface via un flux SSE.

## Architecture du Système

1. **Frontend Web (React / TypeScript / Vite) :** Curseur de vitesse, presets, RPM en temps réel. Servi par Nginx en production et relié à l'API via un proxy `/api`.
2. **Backend API (Node.js / Fastify) :** `POST /api/fan` valide la consigne (`0-100`) et la publie sur le topic MQTT ; `GET /api/events` relaie les retours de l'ESP en SSE ; `GET /api/fan` expose le dernier état connu.
3. **Broker MQTT (Eclipse Mosquitto) :** Infrastructure **partagée** entre tous les projets IoT du Raspberry (un seul broker par machine). Il vit dans le dépôt `~/mosquitto` ; ce projet s'y connecte en simple client via `host.docker.internal:1883` (surchargeable par `.env` : `MQTT_HOST`, `MQTT_PORT`).
4. **Firmware ESP8266 (C++ / Arduino) :** Pilote le ventilateur en PWM 25 kHz (GPIO2, broche 4 du connecteur) et compte les impulsions du tachymètre (GPIO3 / RX, broche 3 du connecteur) sur une fenêtre de 1 s. À la réception d'une consigne, il l'applique et publie un acquittement.

## Topics MQTT

| Topic | Sens | Payload |
|---|---|---|
| `bureau/fan/speed/set` | API → ESP | Consigne `0`-`100` (message retenu) |
| `bureau/fan/log` | ESP → API | JSON : `speed_set` (acquittement), `telemetry` (consigne + RPM, 1 Hz), `error` |
| `bureau/fan/status` | ESP → API | Présence : `online` (naissance) / `offline` (Last Will), messages retenus |

## Installation & Lancement

### 1. Configuration du Hardware (ESP8266)
Le code source se trouve dans le dossier `esp8266/`. Le projet est configuré avec **PlatformIO**.
- Copiez `config.ini.exemple` vers `config.ini` et ajoutez vos identifiants WiFi ainsi que la ou les adresses de votre serveur MQTT (`MQTT_SERVERS`, séparées par des virgules et essayées tour à tour : par exemple les adresses Ethernet et WiFi du Raspberry).
- Compilez et téléversez le code C++ sur votre ESP8266. L'environnement par défaut `esp01s` cible l'ESP-01S de la carte porteuse (`hardware/`) : `pio run -t upload`. Avec un adaptateur USB sans reset automatique, placez l'ESP en mode programmation (GPIO0 à GND) **au branchement**. L'env `esp12e` reste disponible pour un module à 4 Mo de flash.

**Brochage** (connecteur ventilateur PWM 4 broches) :

| Broche ventilateur | Signal | ESP8266 |
|---|---|---|
| 1 | GND | GND |
| 2 | +12 V | — (alimentation externe) |
| 3 | Tachymètre (collecteur ouvert) | GPIO3 (RX) |
| 4 | PWM control 25 kHz | GPIO2 |

> Le tachymètre occupe **RX**. La liaison série est donc ouverte en `SERIAL_TX_ONLY` :
> les logs sortent normalement, mais l'ESP ne peut rien recevoir sur l'UART. Corollaire :
> **débranchez le ventilateur avant un téléversement USB**, sinon ses impulsions
> entrent en conflit avec les données envoyées par le programmateur sur RX.

Un environnement de diagnostic `pwm_test` (rampe PWM seule, sans WiFi ni MQTT) permet
d'isoler la chaîne ESP → PCB → ventilateur : `pio run -e pwm_test -t upload`.

### 2. Prérequis : le broker MQTT partagé
Le broker Mosquitto est une infrastructure commune au Raspberry, gérée dans le dépôt `~/mosquitto`. Démarrez-le d'abord s'il ne tourne pas déjà :

```bash
cd ~/mosquitto
docker compose up -d
```

### 3. Lancement de la stack Docker

```bash
cd fan_controller

# Lancez les conteneurs en tâche de fond
docker compose up -d --build
```

L'interface web est disponible sur `http://localhost:18081`. En mode développement, copiez `docker-compose.override.yaml.exemple` vers `docker-compose.override.yaml` : Vite est alors aussi exposé sur `http://localhost:5175`.
