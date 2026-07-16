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
4. **Firmware ESP8266 (C++ / Arduino) :** Pilote le ventilateur en PWM 25 kHz et mesure le RPM par période entre impulsions du tachymètre. À la réception d'une consigne, il l'applique et publie un acquittement. Deux environnements PlatformIO : `esp12e` (carte de dev, PWM=GPIO5, tachy=GPIO4) et `esp01s` (carte porteuse, PWM=GPIO2, tachy=GPIO3/RX).

## Électronique (carte porteuse)

Le dossier [`hardware/`](hardware/) contient un projet KiCad complet : une carte de 98,5 × 20 mm alimentée en USB-C Power Delivery (12 V) qui relie un module trigger PD, un buck 3,3 V, un ESP-01S sur support et, en bout de carte, une embase 4 broches au standard Intel sur laquelle le ventilateur PWM se clipse directement. Gerbers prêts à envoyer en fabrication et guide d'assemblage : voir [hardware/README.md](hardware/README.md).

## Topics MQTT

| Topic | Sens | Payload |
|---|---|---|
| `bureau/fan/speed/set` | API → ESP | Consigne `0`-`100` (message retenu) |
| `bureau/fan/log` | ESP → API | JSON : `speed_set` (acquittement), `telemetry` (consigne + RPM, 1 Hz), `error` |
| `bureau/fan/status` | ESP → API | Présence : `online` (naissance) / `offline` (Last Will), messages retenus |

## Installation & Lancement

### 1. Configuration du Hardware (ESP8266)
Le code source se trouve dans le dossier `esp8266/`. Le projet est configuré avec **PlatformIO**.
- Copiez `config.ini.exemple` vers `config.ini` et ajoutez vos identifiants WiFi ainsi que l'IP de votre serveur MQTT (celle du Raspberry).
- Compilez et téléversez le code C++ sur votre ESP8266 : `pio run -e esp12e -t upload` (carte de dev) ou `pio run -e esp01s -t upload` (ESP-01S de la carte porteuse, à flasher sur un programmeur USB dédié).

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
