// Arcade controller for the Arduino Mega 2560.
// Buttons go between pins 22-45 and GND (internal pull-ups, no resistors).
//
// Sends "S" + 6 hex digits + newline at 115200 baud. Bit 0 is pin 22, bit 23
// is pin 45, 1 = pressed. Sent on every change, and every 100 ms so the PC can
// recover from a lost message and notice when the board stops responding.

const uint8_t FIRST_PIN = 22;
const uint8_t PIN_COUNT = 24;
const uint8_t DEBOUNCE_MS = 5;
const uint8_t HEARTBEAT_MS = 100;

uint32_t state = 0;
unsigned long changedAt[PIN_COUNT];
unsigned long sentAt = 0;

void sendState() {
  char message[9];
  snprintf_P(message, sizeof(message), PSTR("S%06lX\n"), (unsigned long)state);
  Serial.print(message);
  sentAt = millis();
}

void setup() {
  for (uint8_t i = 0; i < PIN_COUNT; i++) {
    pinMode(FIRST_PIN + i, INPUT_PULLUP);
  }
  Serial.begin(115200);
}

void loop() {
  unsigned long now = millis();
  uint32_t next = state;
  for (uint8_t i = 0; i < PIN_COUNT; i++) {
    uint32_t mask = 1UL << i;
    bool pressed = digitalRead(FIRST_PIN + i) == LOW;
    // React at once, then ignore that pin while its contacts bounce.
    if (pressed != ((state & mask) != 0) && now - changedAt[i] >= DEBOUNCE_MS) {
      next ^= mask;
      changedAt[i] = now;
    }
  }
  if (next != state || now - sentAt >= HEARTBEAT_MS) {
    state = next;
    sendState();
  }
}
