#include <ESP32Servo.h>
#include <math.h>

// Unloaded bench test for the original ESP32 DevKit; 115200 baud, newline.
// No force control or speed limit. Do not wear the glove during testing.
// A normally closed switch from GPIO23 to GND is required to enable PWM.
const int FLEX[] = {32, 33, 34, 35};
const int SERVO[] = {26, 27, 14, 25};
const int STOP_PIN = 23;
Servo motors[4];
int raw[4] = {}, openValue[4] = {}, curlValue[4] = {}, travel[4] = {};
float filtered[4] = {};
int pulseMin[4] = {1000, 1000, 1000, 1000};
int pulseMax[4] = {2000, 2000, 2000, 2000};
const float ADC_FILTER_ALPHA = 0.2f;
const float ANGLE_DEADBAND = 2.0f;
bool haveOpen[4] = {}, haveCurl[4] = {}, following[4] = {};
float commanded[4] = {};
String input;
bool overflow = false;
unsigned long lastSample = 0, lastPrint = 0;

void stopAll() {
  for (int i = 0; i < 4; ++i) {
    following[i] = false;
    if (motors[i].attached()) motors[i].detach();
  }
  Serial.println("PWM stopped. Cut servo power and release any remaining tension.");
}

bool attachAtZero(int i) {
  if (digitalRead(STOP_PIN) != LOW) {
    Serial.println("Stop loop open: close the GPIO23-to-GND switch first.");
    return false;
  }
  if (!motors[i].attached()) {
    motors[i].setPeriodHertz(50);
    motors[i].attach(SERVO[i], pulseMin[i], pulseMax[i]);
    if (!motors[i].attached()) { Serial.println("Servo attach failed."); return false; }
  }
  commanded[i] = 0;
  motors[i].write(0);
  return true;
}

void printHelp() {
  Serial.println("Commands: open N | curl N | zero N | move N DEG | follow N DEG | pulse N MIN MAX | stop | status");
  Serial.println("pulse values in microseconds; stop before changing. Use the actual servo specifications.");
  Serial.println("N: 1=index, 2=middle, 3=ring, 4=pinky. Follow requires open, curl and zero first.");
  Serial.println("Example: open 1, curl 1, zero 1, follow 1 10 (send each as a separate line).");
  Serial.println("Off-hand unloaded bench only. Servo attachment or a new target can move suddenly.");
}

void runCommand(String cmd) {
  cmd.trim();
  if (cmd == "stop") { stopAll(); return; }
  if (cmd == "status" || cmd == "help") { printHelp(); return; }
  char action[12] = {}, extra = 0;
  int finger = 0, degrees = 0, fourth = 0;
  int fields = sscanf(cmd.c_str(), "%11s %d %d %d %c", action, &finger, &degrees, &fourth, &extra);
  if (finger < 1 || finger > 4 || fields < 2) { Serial.println("Invalid command; type help."); return; }
  int i = finger - 1;
  if (strcmp(action, "open") == 0 && fields == 2) {
    following[i] = false; openValue[i] = (int)roundf(filtered[i]); haveOpen[i] = true;
    Serial.printf("Finger %d straight ADC = %d\n", finger, openValue[i]);
  } else if (strcmp(action, "curl") == 0 && fields == 2) {
    following[i] = false; curlValue[i] = (int)roundf(filtered[i]); haveCurl[i] = true;
    Serial.printf("Finger %d curled ADC = %d\n", finger, curlValue[i]);
  } else if (strcmp(action, "zero") == 0 && fields == 2) {
    following[i] = false;
    if (attachAtZero(i)) Serial.printf("Finger %d commanded to 0 degrees.\n", finger);
  } else if (strcmp(action, "move") == 0 && fields == 3) {
    if (!motors[i].attached() || digitalRead(STOP_PIN) != LOW) {
      Serial.println("Close stop loop and send zero N first."); return;
    }
    if (degrees < 0 || degrees > 180) { Serial.println("Angle must be 0 to 180."); return; }
    following[i] = false; commanded[i] = degrees; motors[i].write(degrees);
    Serial.printf("Finger %d commanded to %d degrees.\n", finger, degrees);
  } else if (strcmp(action, "pulse") == 0 && fields == 4) {
    if (motors[i].attached()) { Serial.println("Send stop before changing pulse endpoints."); return; }
    if (degrees < 500 || fourth > 2500 || degrees >= fourth) {
      Serial.println("Invalid pulse endpoints; use verified servo specifications within 500-2500 us."); return;
    }
    pulseMin[i] = degrees; pulseMax[i] = fourth;
    Serial.printf("Finger %d pulse endpoints set to %d-%d us.\n", finger, degrees, fourth);
  } else if (strcmp(action, "follow") == 0 && fields == 3) {
    if (!haveOpen[i] || !haveCurl[i] || openValue[i] == curlValue[i]) {
      Serial.println("Capture distinct open and curl readings first."); return;
    }
    if (!motors[i].attached() || digitalRead(STOP_PIN) != LOW) {
      Serial.println("Close stop loop and send zero N first."); return;
    }
    if (degrees < 1 || degrees > 180) {
      Serial.println("With zero at 0, travel must be 1 to 180 degrees."); return;
    }
    travel[i] = degrees; following[i] = true;
    Serial.printf("Finger %d follows sensor, 0 to %d degrees; no speed limit.\n", finger, degrees);
  } else Serial.println("Invalid command; type help.");
}

void setup() {
  Serial.begin(115200);
  pinMode(STOP_PIN, INPUT_PULLUP);
  analogReadResolution(12);
  analogSetAttenuation(ADC_11db);
  for (int i = 0; i < 4; ++i) filtered[i] = raw[i] = analogRead(FLEX[i]);
  input.reserve(64);
  printHelp();
}

void loop() {
  if (digitalRead(STOP_PIN) != LOW) {
    for (int i = 0; i < 4; ++i) if (motors[i].attached()) { stopAll(); break; }
  }
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\r') continue;
    if (c == '\n') {
      if (overflow) Serial.println("Command too long; ignored.");
      else if (input.length()) runCommand(input);
      input = ""; overflow = false;
    } else if (!overflow && input.length() < 63) input += c;
    else overflow = true;
  }
  unsigned long now = millis();
  if (now - lastSample >= 50) {
    lastSample = now;
    for (int i = 0; i < 4; ++i) {
      raw[i] = analogRead(FLEX[i]);
      filtered[i] += ADC_FILTER_ALPHA * (raw[i] - filtered[i]);
      if (following[i] && motors[i].attached() && digitalRead(STOP_PIN) == LOW) {
        float fraction = constrain((filtered[i] - openValue[i]) / (curlValue[i] - openValue[i]), 0.0f, 1.0f);
        float target = fraction * travel[i];
        if (fabsf(target - commanded[i]) >= ANGLE_DEADBAND || (target == 0 && commanded[i] != 0) || (target == travel[i] && commanded[i] != travel[i])) {
          commanded[i] = target;
          motors[i].write((int)roundf(commanded[i]));
        }
      }
    }
  }
  if (now - lastPrint >= 500) {
    lastPrint = now;
    Serial.printf("ADC I:%d M:%d R:%d P:%d | target degrees I:", raw[0], raw[1], raw[2], raw[3]);
    for (int i = 0; i < 4; ++i) {
      if (i) Serial.print(i == 1 ? " M:" : i == 2 ? " R:" : " P:");
      if (motors[i].attached()) Serial.print(commanded[i], 1); else Serial.print("off");
    }
    Serial.printf(" | filtered I:%.0f M:%.0f R:%.0f P:%.0f\n", filtered[0], filtered[1], filtered[2], filtered[3]);
  }
}
