#include <Arduino.h>

// Définition des constantes d'assignation matérielle
const uint8_t PIN_PWM_VENTILATEUR = 5;  
const uint8_t PIN_TACHYMETRE = 4;       

// Registre volatile pour l'ISR
volatile unsigned int compteurImpulsions = 0; 
volatile unsigned long dernierTempsImpulsion = 0; // Allocation mémoire requise pour le filtre temporel

// Variables d'état pour la routine de caractérisation
unsigned long tempsPrecedent = 0;
uint8_t etatBalayage = 0; 
// État 0 : Phase de stabilisation (4000 ms)
// État 1 : Phase d'intégration et journalisation (1000 ms)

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
  
  // Configuration de la topologie de sortie et activation de la modulation
  analogWriteMode(PIN_PWM_VENTILATEUR, valeurPwm, true);
  analogWrite(PIN_PWM_VENTILATEUR, valeurPwm); // Directive de commutation activée
}

void setup() {
  Serial.begin(115200);

  // 2. Correction du dépassement de capacité par alignement de la plage
  analogWriteRange(1023);

  initialiserVentilateur();
  pinMode(PIN_TACHYMETRE, INPUT);
  attachInterrupt(digitalPinToInterrupt(PIN_TACHYMETRE), compterImpulsion, FALLING);
  
  Serial.println("Initialisation du protocole d'acquisition de la fonction de transfert...");
  Serial.println("PWM(%)\tRPM"); // En-tête tabulaire pour exportation
  
  definirVitesse(35);
  tempsPrecedent = millis();
}

void loop() {
  unsigned long tempsActuel = millis();
  
  // Évaluation de la fenêtre d'intégration (1000 ms)
  if (tempsActuel - tempsPrecedent >= 1000) {
    
    // Transfert atomique du registre dans une section critique
    noInterrupts();
    unsigned int impulsionsCopiees = compteurImpulsions;
    compteurImpulsions = 0;
    interrupts();
    
    // Résolution : 2 impulsions/révolution, fenêtre d'intégration de 1 Hz
    unsigned int rpm = impulsionsCopiees * 30;
    
    // Transmission des données de télémétrie sur le bus UART
    Serial.println(rpm);
    
    // Réarmement du registre d'état temporel
    tempsPrecedent = tempsActuel;
  }
}