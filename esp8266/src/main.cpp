#include <Arduino.h>
#include <ESP8266WiFi.h>
#include <PubSubClient.h>

// Configuration
const char* ssid = WIFI_SSID;
const char* password = WIFI_PASS;
const uint16_t mqtt_port = 1883;

// Adresses du broker, séparées par des virgules, essayées tour à tour : le
// broker peut changer d'adresse (ex. Raspberry joint en Ethernet ou en WiFi).
// MQTT_SERVER (une seule adresse) reste accepté pour les anciens config.ini.
#if defined(MQTT_SERVERS)
const char* mqtt_servers_config = MQTT_SERVERS;
#elif defined(MQTT_SERVER)
const char* mqtt_servers_config = MQTT_SERVER;
#else
#error "Définir MQTT_SERVERS (ou MQTT_SERVER) dans config.ini"
#endif
const uint8_t MQTT_SERVERS_MAX = 4;
// Copie découpée de la liste : PubSubClient garde le pointeur passé à
// setServer(), le stockage doit donc vivre aussi longtemps que le programme.
char mqttServersStorage[128];
const char* mqttServers[MQTT_SERVERS_MAX];
uint8_t mqttServerCount = 0;
// Adresse en cours. Elle ne change qu'après un échec : une reconnexion
// commence donc toujours par la dernière adresse qui a fonctionné.
uint8_t mqttServerIndex = 0;
// Échecs consécutifs dans le tour en cours ; le cooldown n'intervient
// qu'une fois toutes les adresses essayées.
uint8_t mqttFailuresInRound = 0;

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

// Registre volatile pour l'ISR
volatile unsigned int compteurImpulsions = 0;
volatile unsigned long dernierTempsImpulsion = 0; // Allocation mémoire requise pour le filtre temporel

// Fenêtre d'intégration du tachymètre et état publié dans la télémétrie
unsigned long tempsPrecedent = 0;
const uint32_t FENETRE_INTEGRATION = 1000;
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
void parseMqttServers();
void useMqttServer(uint8_t index);

// 3. Filtrage temporel actif en mémoire IRAM
IRAM_ATTR void compterImpulsion() {
    unsigned long tempsActuel = micros();

    // Filtre passe-bas logiciel : Temps mort de 8000 us
    if (tempsActuel - dernierTempsImpulsion > 8000) {
        compteurImpulsions++;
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

// Intègre les impulsions du tachymètre sur la fenêtre de 1 s puis publie la
// télémétrie (consigne + RPM) sur le topic d'état.
void handleTachymetre() {
    unsigned long tempsActuel = millis();
    if (tempsActuel - tempsPrecedent < FENETRE_INTEGRATION) return;

    // Transfert atomique du registre dans une section critique
    noInterrupts();
    unsigned int impulsionsCopiees = compteurImpulsions;
    compteurImpulsions = 0;
    interrupts();

    // Résolution : 2 impulsions/révolution, normalisé sur la durée réelle de
    // la fenêtre. Elle dépasse 1000 ms quand la boucle a été retenue par un
    // appel réseau bloquant ; un calcul "comme si c'était 1 s" gonflerait le
    // tick d'autant. rpm = (impulsions / 2) * (60000 / durée) :
    unsigned long dureeFenetre = tempsActuel - tempsPrecedent;
    rpmCourant = (unsigned int)((impulsionsCopiees * 30000UL) / dureeFenetre);

    // Réarmement du registre d'état temporel
    tempsPrecedent = tempsActuel;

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

            if (mqttServerCount == 0) {
                Serial.println("Aucune adresse MQTT configurée. Bascule en Cooldown.");
                lastNetworkAttempt = now;
                netState = NET_COOLDOWN;
                break;
            }

            {
                String clientId = "ESP8266Fan-" + WiFi.macAddress();
                clientId.replace(":", "");
                Serial.printf("Tentative MQTT %s:%u (adresse %u/%u)\n",
                              mqttServers[mqttServerIndex], mqtt_port,
                              mqttServerIndex + 1, mqttServerCount);

                // Appel synchrone encapsulé - Blocage borné par le timeout LwIP/PubSubClient.
                // Le Last Will (QoS 1, retenu) est déposé auprès du broker à la connexion.
                if (mqttClient.connect(clientId.c_str(), topic_status, 1, true, "offline")) {
                    Serial.println("Connecté au serveur MQTT !");
                    mqttFailuresInRound = 0;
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
                    Serial.printf("Echec MQTT rc=%d.\n", mqttClient.state());
                    // Adresse suivante, tout de suite tant que le tour n'est pas fini.
                    useMqttServer((mqttServerIndex + 1) % mqttServerCount);
                    if (++mqttFailuresInRound >= mqttServerCount) {
                        // Tour complet en échec : on retombe sur l'adresse de
                        // départ du tour, celle qui a fonctionné en dernier.
                        Serial.println("Toutes les adresses MQTT ont échoué. Bascule en Cooldown.");
                        mqttFailuresInRound = 0;
                        lastNetworkAttempt = now;
                        netState = NET_COOLDOWN;
                    }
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

// Découpe mqtt_servers_config ("a,b,c") dans mqttServers, en ignorant les
// espaces et les éléments vides ; au-delà de MQTT_SERVERS_MAX, le reste est ignoré.
void parseMqttServers() {
    strncpy(mqttServersStorage, mqtt_servers_config, sizeof(mqttServersStorage) - 1);
    mqttServersStorage[sizeof(mqttServersStorage) - 1] = '\0';

    mqttServerCount = 0;
    for (char* item = strtok(mqttServersStorage, ","); item != nullptr; item = strtok(nullptr, ",")) {
        while (*item == ' ') item++;
        char* end = item + strlen(item);
        while (end > item && end[-1] == ' ') *--end = '\0';
        if (*item == '\0') continue;
        if (mqttServerCount == MQTT_SERVERS_MAX) {
            Serial.printf("Plus de %u adresses MQTT, le reste est ignoré.\n", MQTT_SERVERS_MAX);
            break;
        }
        mqttServers[mqttServerCount++] = item;
    }
}

void useMqttServer(uint8_t index) {
    mqttServerIndex = index;
    mqttClient.setServer(mqttServers[index], mqtt_port);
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

    parseMqttServers();
    Serial.printf("\n%u adresse(s) MQTT configurée(s)\n", mqttServerCount);
    if (mqttServerCount > 0) useMqttServer(0);
    mqttClient.setCallback(callback);

    tempsPrecedent = millis();
}

void loop() {
    // Ordonnancement coopératif à complexité amortie O(1)
    handleTachymetre();    // Intégration tachymétrique + télémétrie
    processNetworkFSM();   // Traitement asynchrone non-bloquant du vecteur réseau
}
