// -----------------------------------------------------------------------------
// Test de diagnostic : rampe PWM pure, sans WiFi ni MQTT.
//
// 0 -> 100 % sur 10 s, puis 100 -> 0 % sur 10 s, en boucle.
// Objectif : isoler la chaîne "ESP -> PCB -> ventilateur" de toute la pile
// réseau, pour savoir si le problème vient du matériel ou du firmware.
//
// Build/flash : pio run -e pwm_test -t upload && pio device monitor -e pwm_test
// -----------------------------------------------------------------------------
#include <Arduino.h>

// Broche 4 du connecteur ventilateur (PWM control) sur la PCB.
const uint8_t PIN_PWM_VENTILATEUR = 2;   // GPIO2

// Spécification Intel 4-wire : porteuse 25 kHz.
const uint32_t FREQUENCE_PWM = 25000;
const uint16_t RESOLUTION_PWM = 1023;    // 10 bits

// 100 paliers de 100 ms = 10 s par rampe.
const uint8_t  PALIERS = 100;
const uint32_t PERIODE_PALIER = 100;

uint32_t dernierPalier = 0;
int consigne = 0;   // 0-100
int sens = +1;      // +1 = montée, -1 = descente

void appliquerVitesse(int pourcentage) {
    if (pourcentage < 0) pourcentage = 0;
    if (pourcentage > 100) pourcentage = 100;

    int valeurPwm = map(pourcentage, 0, 100, 0, RESOLUTION_PWM);
    analogWrite(PIN_PWM_VENTILATEUR, valeurPwm);
}

void setup() {
    Serial.begin(115200);
    delay(200);
    Serial.println();
    Serial.println(F("=== Test rampe PWM ventilateur (sans reseau) ==="));
    Serial.printf("Broche PWM : GPIO%u\n", PIN_PWM_VENTILATEUR);
    Serial.printf("Porteuse   : %lu Hz, resolution %u\n",
                  (unsigned long)FREQUENCE_PWM, RESOLUTION_PWM);
    Serial.println(F("Rampe 0->100 %% en 10 s, puis 100->0 %% en 10 s.\n"));

    // L'ordre compte : la plage et la fréquence doivent être fixées avant le
    // premier analogWrite, sinon le premier cycle sort à la porteuse par
    // défaut (1 kHz), audible sur le ventilateur.
    analogWriteRange(RESOLUTION_PWM);
    analogWriteFreq(FREQUENCE_PWM);

    pinMode(PIN_PWM_VENTILATEUR, OUTPUT);
    appliquerVitesse(0);

    dernierPalier = millis();
}

void loop() {
    uint32_t maintenant = millis();
    if (maintenant - dernierPalier < PERIODE_PALIER) return;
    dernierPalier = maintenant;

    consigne += sens;
    if (consigne >= (int)PALIERS) { consigne = PALIERS; sens = -1; }
    else if (consigne <= 0)       { consigne = 0;       sens = +1; }

    appliquerVitesse(consigne);

    // Une ligne tous les 5 % : assez pour suivre la rampe sans noyer l'UART.
    if (consigne % 5 == 0) {
        Serial.printf("%s %3d %%  (pwm=%4d)\n",
                      sens > 0 ? "^" : "v",
                      consigne,
                      (int)map(consigne, 0, 100, 0, RESOLUTION_PWM));
    }
}
