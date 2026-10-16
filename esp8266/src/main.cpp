#include <Arduino.h>
#include <ESP8266WiFi.h>
#include <PubSubClient.h>

// Configuration
const char* ssid = WIFI_SSID;
const char* password = WIFI_PASS;
const char* mqtt_server = MQTT_SERVER;
const uint16_t mqtt_port = 1883;

// Topiques MQTT
const char* topic_command = "bureau/fan/speed/set";
const char* topic_state   = "bureau/fan/log";
// Présence : "online" publié à la connexion, "offline" déposé par le broker
// via le Last Will si la liaison meurt (~1,5x le keepalive). Retenu, pour que
// tout abonné connaisse l'état courant dès sa souscription.
const char* topic_status  = "bureau/fan/status";

// Définition des constantes d'assignation matérielle (câblage de la PCB)
// Broche 4 du connecteur ventilateur (PWM control) -> GPIO2.
const uint8_t PIN_PWM_VENTILATEUR = 2;
// Broche 3 du connecteur ventilateur (tachymètre) -> GPIO3, soit RX de l'UART0.
// La liaison série est donc ouverte en TX seul (cf. setup) pour rendre la
// broche au GPIO ; les logs sortent, mais l'ESP ne peut plus rien recevoir.
const uint8_t PIN_TACHYMETRE = 3;

WiFiClient wifiNetworkClient;
PubSubClient mqttClient(wifiNetworkClient);

// Registres volatiles pour l'ISR : période entre les deux dernières impulsions
// valides (µs) et horodatage de la dernière, qui sert aussi à détecter l'arrêt.
volatile unsigned long periodeImpulsion = 0;
volatile unsigned long dernierTempsImpulsion = 0;

// Cadence de publication de la télémétrie et état publié
unsigned long tempsPrecedent = 0;
const uint32_t INTERVALLE_TELEMETRIE = 1000;
// Sans impulsion depuis ce délai, le ventilateur est considéré à l'arrêt :
// 1,5 s équivaut à moins de 20 RPM, sous le régime minimal d'un ventilateur.
const uint32_t TIMEOUT_ARRET_US = 1500000;
int vitesseCourante = 0; // Consigne appliquée (0-100)
unsigned int rpmCourant = 0;

// Définition des états de l'automate réseau (FSM)
enum NetworkState {
    NET_INIT,
    NET_WIFI_CONNECTING,
    NET_WIFI_WAIT,
    NET_MQTT_CONNECTING,
    NET_CONNECTED,
    NET_COOLDOWN
};

NetworkState netState = NET_INIT;
uint32_t lastNetworkAttempt = 0;
// Timeout d'association WiFi + DHCP : assez large pour les box lentes (sinon
// l'ESP abandonne avant la fin de la négociation et boucle indéfiniment).
const uint32_t WIFI_CONNECT_TIMEOUT = 20000;
// Délai de temporisation avant une nouvelle tentative après un échec.
const uint32_t COOLDOWN_DURATION = 5000;

// Dimensionné pour le plus long JSON (telemetry avec percent + rpm + ts 32 bits).
char buffer[96];
const uint16_t MESSAGE_MAX_LENGTH = 8;

// Déclaration préalable des fonctions
void definirVitesse(int pourcentage);
void handleTachymetre();
void processNetworkFSM();

// 3. Filtrage temporel actif en mémoire IRAM
IRAM_ATTR void compterImpulsion() {
    unsigned long tempsActuel = micros();
    unsigned long delta = tempsActuel - dernierTempsImpulsion;

    // Filtre passe-bas logiciel : Temps mort de 8000 us. Plafonne la mesure
    // à 3750 RPM, hors de portée d'un ventilateur standard.
    if (delta > 8000) {
        periodeImpulsion = delta;
        dernierTempsImpulsion = tempsActuel;
    }
}

void initialiserVentilateur() {
    analogWriteFreq(25000);
}

void definirVitesse(int pourcentage) {
    // Saturation de sécurité de la variable d'entrée
    if (pourcentage < 0) pourcentage = 0;
    if (pourcentage > 100) pourcentage = 100;

    // Interpolation linéaire vers la résolution du timer matériel (10 bits)
    int valeurPwm = map(pourcentage, 0, 100, 0, 1023);

    // Activation de la modulation. analogWrite() configure lui-même la broche
    // en sortie push-pull, ce qu'attend l'entrée PWM du ventilateur.
    analogWrite(PIN_PWM_VENTILATEUR, valeurPwm);

    vitesseCourante = pourcentage;
}

// Convertit le payload en consigne 0-100. Refuse tout ce qui n'est pas un
// entier pur dans la plage (payload vide, caractères parasites, hors bornes).
bool parseVitesse(const char* message, int* vitesse) {
    if (message[0] == '\0') return false;
    char* fin = nullptr;
    long valeur = strtol(message, &fin, 10);
    if (*fin != '\0') return false;
    if (valeur < 0 || valeur > 100) return false;
    *vitesse = (int)valeur;
    return true;
}

void callback(char* topic, byte* payload, unsigned int length) {
    char message[MESSAGE_MAX_LENGTH + 1];
    if (length > MESSAGE_MAX_LENGTH) {
        mqttClient.publish(topic_state, "{\"event\":\"error\",\"reason\":\"payload_too_large\"}");
        Serial.printf("payload trop grand, size: %d, max: %d\n", length, MESSAGE_MAX_LENGTH);
        return;
    }

    memcpy(message, payload, length);
    message[length] = '\0';
    Serial.printf("Message reçu [%s] %s\n", topic, message);

    if (strcmp(topic, topic_command) == 0) {
        int vitesse = 0;
        if (parseVitesse(message, &vitesse)) {
            definirVitesse(vitesse);
            snprintf(buffer, sizeof(buffer),
                     "{\"event\":\"speed_set\",\"percent\":%d,\"ts\":%lu}", vitesse, millis());
            mqttClient.publish(topic_state, buffer);
        } else {
            mqttClient.publish(topic_state, "{\"event\":\"error\",\"reason\":\"invalid_speed\"}");
            Serial.printf("Consigne [%s] invalide\n", message);
        }
    }
}

// Mesure par période : le RPM est déduit du temps écoulé entre les deux
// dernières impulsions (2 impulsions/révolution), puis publié à cadence fixe
// sur le topic d'état. La résolution est quasi continue, contre des paliers
// de 30 RPM avec l'ancien comptage d'impulsions sur fenêtre d'une seconde.
void handleTachymetre() {
    unsigned long tempsActuel = millis();
    if (tempsActuel - tempsPrecedent < INTERVALLE_TELEMETRIE) return;
    tempsPrecedent = tempsActuel;

    // Transfert atomique des registres partagés avec l'ISR
    noInterrupts();
    unsigned long periodeCopiee = periodeImpulsion;
    unsigned long derniereImpulsionCopiee = dernierTempsImpulsion;
    interrupts();

    // rpm = 60e6 / (2 * période en µs). Sans impulsion récente, la dernière
    // période mesurée est obsolète : on publie 0 plutôt qu'un régime figé.
    if (periodeCopiee == 0 || micros() - derniereImpulsionCopiee > TIMEOUT_ARRET_US) {
        rpmCourant = 0;
    } else {
        rpmCourant = (unsigned int)(30000000UL / periodeCopiee);
    }

    if (mqttClient.connected()) {
        snprintf(buffer, sizeof(buffer),
                 "{\"event\":\"telemetry\",\"percent\":%d,\"rpm\":%u,\"ts\":%lu}",
                 vitesseCourante, rpmCourant, millis());
        mqttClient.publish(topic_state, buffer);
    }

    // Transmission des données de télémétrie sur le bus UART
    Serial.printf("%d%%\t%u RPM\n", vitesseCourante, rpmCourant);
}

void processNetworkFSM() {
    uint32_t now = millis();

    switch (netState) {
        case NET_INIT:
            WiFi.persistent(false);
            WiFi.mode(WIFI_STA);
            WiFi.setAutoConnect(false);     // Désactivation de la FSM interne d'Espressif (L2)
            WiFi.setAutoReconnect(false);   // Reprise du contrôle logiciel absolu de la couche liaison
            netState = NET_WIFI_CONNECTING;
            break;

        case NET_WIFI_CONNECTING:
            Serial.printf("Connexion au WiFi: %s\n", ssid);
            WiFi.begin(ssid, password);
            lastNetworkAttempt = now;
            netState = NET_WIFI_WAIT;
            break;

        case NET_WIFI_WAIT:
            if (WiFi.status() == WL_CONNECTED) {
                Serial.printf("\nWiFi connecté. IP: %s\n", WiFi.localIP().toString().c_str());
                netState = NET_MQTT_CONNECTING;
            } else if (now - lastNetworkAttempt >= WIFI_CONNECT_TIMEOUT) {
                Serial.println("\nTimeout WiFi. Bascule en Cooldown.");
                WiFi.disconnect();
                lastNetworkAttempt = now;
                netState = NET_COOLDOWN;
            }
            break;

        case NET_MQTT_CONNECTING:
            if (WiFi.status() != WL_CONNECTED) {
                netState = NET_WIFI_CONNECTING;
                break;
            }

            {
                String clientId = "ESP8266Fan-" + WiFi.macAddress();
                clientId.replace(":", "");
                Serial.printf("Tentative MQTT %s:%u\n", mqtt_server, mqtt_port);

                // Appel synchrone encapsulé - Blocage borné par le timeout LwIP/PubSubClient.
                // Le Last Will (QoS 1, retenu) est déposé auprès du broker à la connexion.
                if (mqttClient.connect(clientId.c_str(), topic_status, 1, true, "offline")) {
                    Serial.println("Connecté au serveur MQTT !");
                    // Message de naissance : annule l'éventuel "offline" retenu.
                    mqttClient.publish(topic_status, "online", true);
                    // L'API publie la consigne avec le flag retain : le broker
                    // renvoie la dernière vitesse dès l'abonnement, donc le
                    // ventilateur reprend son régime après un redémarrage.
                    // QoS 1 (at least once) : une consigne peut arriver en
                    // double sur un lien instable, sans conséquence puisque
                    // ré-appliquer le même pourcentage est idempotent.
                    mqttClient.subscribe(topic_command, 1);
                    netState = NET_CONNECTED;
                } else {
                    Serial.printf("Echec MQTT rc=%d. Bascule en Cooldown.\n", mqttClient.state());
                    lastNetworkAttempt = now;
                    netState = NET_COOLDOWN;
                }
            }
            break;

        case NET_CONNECTED:
            if (WiFi.status() != WL_CONNECTED || !mqttClient.connected()) {
                Serial.println("Perte de liaison (L2 ou L7).");
                netState = NET_COOLDOWN;
                lastNetworkAttempt = now;
            } else {
                mqttClient.loop(); // Traitement des buffers réseau entrants
            }
            break;

        case NET_COOLDOWN:
            // Interdiction stricte de toute opération réseau pendant la fenêtre de temporisation
            if (now - lastNetworkAttempt >= COOLDOWN_DURATION) {
                netState = (WiFi.status() == WL_CONNECTED) ? NET_MQTT_CONNECTING : NET_WIFI_CONNECTING;
            }
            break;
    }
}

void setup() {
    // TX seul : GPIO3 (RX) est câblé au tachymètre, l'UART ne doit pas le
    // revendiquer. Serial.print reste disponible, Serial.read ne l'est plus.
    Serial.begin(115200, SERIAL_8N1, SERIAL_TX_ONLY);

    // 2. Correction du dépassement de capacité par alignement de la plage
    analogWriteRange(1023);

    initialiserVentilateur();
    // Le tachymètre est une sortie à collecteur ouvert : sans résistance de
    // tirage, la ligne flotte et aucune impulsion n'est comptée. Le pull-up
    // interne rend la mesure indépendante de la présence d'un tirage sur la PCB.
    pinMode(PIN_TACHYMETRE, INPUT_PULLUP);
    attachInterrupt(digitalPinToInterrupt(PIN_TACHYMETRE), compterImpulsion, FALLING);

    // État nominal au démarrage : ventilateur à l'arrêt tant qu'aucune consigne
    // n'est reçue (la consigne retenue par le broker arrive dès la connexion MQTT).
    definirVitesse(0);

    mqttClient.setServer(mqtt_server, mqtt_port);
    mqttClient.setCallback(callback);

    tempsPrecedent = millis();
}

void loop() {
    // Ordonnancement coopératif à complexité amortie O(1)
    handleTachymetre();    // Intégration tachymétrique + télémétrie
    processNetworkFSM();   // Traitement asynchrone non-bloquant du vecteur réseau
}
