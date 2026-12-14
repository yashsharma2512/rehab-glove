#pragma once
// Change these locally before uploading; do not share real passwords.
const char *STA_SSID = "YOUR_ROUTER_SSID";
const char *STA_PASSWORD = "YOUR_ROUTER_PASSWORD";
const char *AP_SSID = "RehabGlove";
const char *AP_PASSWORD = "change-glove-wifi";  // >=8 characters
const char *DEVICE_KEY = "change-this-device-key"; // Match GLOVE_DEVICE_KEY in Python

// Keep false until mechanism is bench tested and safe travel is established.
constexpr bool ALLOW_ASSISTANCE = false;
const int REST_ANGLE[4] = {0, 0, 0, 0};
const int BEND_ANGLE[4] = {0, 0, 0, 0}; // Set individually after mechanical testing
const int THRESHOLD[4] = {2000, 2000, 2000, 2000};
const bool BEND_INCREASES[4] = {false, false, false, false}; // For 3.3V -> flex -> ADC -> 10k -> GND
constexpr int SERVO_MIN_US = 500; // Verify against actual servo model
constexpr int SERVO_MAX_US = 2500;
