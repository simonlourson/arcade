// Wiring test for the Arduino Mega 2560.
// Connect a button between any pin from 2 to 69 (A0-A15 are 54-69) and GND.
// Every press and release is printed over serial at 115200 baud.

const uint8_t FIRST_PIN = 2;  // 0 and 1 are used by the USB serial link
const uint8_t LAST_PIN = 69;  // A15
const uint8_t DEBOUNCE_MS = 5;

bool pressed[LAST_PIN + 1];
unsigned long changedAt[LAST_PIN + 1];

void report(uint8_t pin, bool isPressed) {
  Serial.print(isPressed ? F("PRESSED  ") : F("RELEASED "));
  if (pin >= A0) {
    Serial.print('A');
    Serial.println(pin - A0);
  } else {
    Serial.println(pin);
  }
}

void setup() {
  Serial.begin(115200);
  for (uint8_t pin = FIRST_PIN; pin <= LAST_PIN; pin++) {
    pinMode(pin, INPUT_PULLUP);
  }
  delay(10);
  Serial.println(F("READY"));
}

void loop() {
  unsigned long now = millis();
  for (uint8_t pin = FIRST_PIN; pin <= LAST_PIN; pin++) {
    bool isPressed = digitalRead(pin) == LOW;
    if (isPressed != pressed[pin] && now - changedAt[pin] >= DEBOUNCE_MS) {
      pressed[pin] = isPressed;
      changedAt[pin] = now;
      report(pin, isPressed);
    }
  }
}
