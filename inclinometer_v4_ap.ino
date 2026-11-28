 #include <WiFi.h>
#include <Wire.h>
#include <WebSocketsClient.h>
#include <math.h>

// Digital Inclinometer V3
// Hardware: ESP32 + MPU6050 (GY-521 or equivalent)
// I2C: SDA=GPIO4, SCL=GPIO6, address=0x68

#define SDA_PIN 21
#define SCL_PIN 22
#define MPU_ADDR 0x68

// Enter your Wi-Fi password locally. Do not publish this file with credentials.
// The ESP32 creates its own Wi-Fi network; join your Mac to it.
const char* AP_SSID = "Inclinometer";
const char* AP_PASSWORD = "incl12345";

// Your Mac's current LAN address, confirmed by ipconfig.
const char* SERVER_HOST = "192.168.4.2"; // Mac address on the ESP32 network
const uint16_t SERVER_PORT = 8000;
const char* WS_PATH = "/ws/esp32";

WebSocketsClient webSocket;

const float RAD_TO_DEG_F = 57.2957795f;
const float COMP_ALPHA = 0.98f;
const float OUTPUT_ALPHA = 0.22f;
const uint32_t SAMPLE_US = 10000; // 100 Hz

float gyroXBias = 0.0f;
float gyroYBias = 0.0f;
float pitch = 0.0f, roll = 0.0f;
float pitchZero = 0.0f, rollZero = 0.0f;
float pitchOut = 0.0f, rollOut = 0.0f;

float accelRms = 0.0f;
float accelDevHistory[20] = {0};
uint8_t accelDevIndex = 0;
uint8_t accelDevCount = 0;
float accelDevSumSq = 0.0f;

bool stationary = false;
bool moving = false;
bool vibration = false;
uint32_t stillSinceMs = 0;

uint32_t lastSampleUs = 0;
uint32_t lastSendMs = 0;
uint32_t lastWifiCheckMs = 0;
uint32_t lastPrintMs = 0;

struct SensorSample {
  float ax, ay, az; // g
  float gx, gy, gz; // degrees/second
};

bool writeRegister(uint8_t reg, uint8_t value) {
  Wire.beginTransmission(MPU_ADDR);
  Wire.write(reg);
  Wire.write(value);
  return Wire.endTransmission() == 0;
}

bool readRegisters(uint8_t startReg, uint8_t* buffer, size_t length) {
  Wire.beginTransmission(MPU_ADDR);
  Wire.write(startReg);
  if (Wire.endTransmission(false) != 0) return false;

  size_t received = Wire.requestFrom((uint8_t)MPU_ADDR, (uint8_t)length, (uint8_t)true);
  if (received != length) {
    while (Wire.available()) Wire.read();
    return false;
  }

  for (size_t i = 0; i < length; i++) {
    if (!Wire.available()) return false;
    buffer[i] = Wire.read();
  }
  return true;
}

int16_t readInt16(const uint8_t* b, int i) {
  return (int16_t)(((uint16_t)b[i] << 8) | b[i + 1]);
}

bool readMPU(SensorSample &s) {
  uint8_t b[14];
  if (!readRegisters(0x3B, b, sizeof(b))) return false;

  int16_t rax = readInt16(b, 0);
  int16_t ray = readInt16(b, 2);
  int16_t raz = readInt16(b, 4);
  int16_t rgx = readInt16(b, 8);
  int16_t rgy = readInt16(b, 10);
  int16_t rgz = readInt16(b, 12);

  // MPU6050 default ranges: +/-2g and +/-250 degrees/sec.
  s.ax = rax / 16384.0f;
  s.ay = ray / 16384.0f;
  s.az = raz / 16384.0f;
  s.gx = rgx / 131.0f;
  s.gy = rgy / 131.0f;
  s.gz = rgz / 131.0f;
  return true;
}

void calculateAccelAngles(const SensorSample &s, float &p, float &r) {
  r = atan2f(s.ay, s.az) * RAD_TO_DEG_F;
  p = atan2f(-s.ax, sqrtf(s.ay * s.ay + s.az * s.az)) * RAD_TO_DEG_F;
}

bool calibrateGyro(uint16_t samples = 500) {
  Serial.println("Calibration: keep the sensor completely still...");
  double sx = 0, sy = 0;
  uint16_t good = 0;
  SensorSample s;

  for (uint16_t i = 0; i < samples; i++) {
    if (readMPU(s)) {
      sx += s.gx;
      sy += s.gy;
      good++;
    }
    delay(5);
  }

  if (good < samples * 0.9f) {
    Serial.println("Calibration failed: too many I2C read errors.");
    return false;
  }

  gyroXBias = (float)(sx / good);
  gyroYBias = (float)(sy / good);

  if (readMPU(s)) {
    calculateAccelAngles(s, pitch, roll);
    pitchOut = pitch;
    rollOut = roll;
  }

  Serial.printf("Calibration complete. Gyro bias X=%.3f Y=%.3f deg/s\n",
                gyroXBias, gyroYBias);
  return true;
}

void resetZero() {
  pitchZero = pitch;
  rollZero = roll;
  Serial.println("Relative zero set.");
}

void addVibrationSample(float accelMagnitude) {
  float deviation = accelMagnitude - 1.0f; // deviation from 1 g
  float oldValue = 0.0f;

  if (accelDevCount == 20) {
    oldValue = accelDevHistory[accelDevIndex];
  } else {
    accelDevCount++;
  }

  accelDevSumSq -= oldValue * oldValue;
  accelDevHistory[accelDevIndex] = deviation;
  accelDevSumSq += deviation * deviation;
  accelDevIndex = (accelDevIndex + 1) % 20;

  accelRms = sqrtf(accelDevSumSq / (float)accelDevCount);
  vibration = accelDevCount >= 10 && accelRms > 0.035f;
}

void updateMotion(const SensorSample &s) {
  float aMag = sqrtf(s.ax*s.ax + s.ay*s.ay + s.az*s.az);
  float gyroMag = sqrtf(s.gx*s.gx + s.gy*s.gy + s.gz*s.gz);
  addVibrationSample(aMag);

  bool instantMotion = fabsf(aMag - 1.0f) > 0.08f || gyroMag > 3.0f;

  if (!instantMotion && fabsf(aMag - 1.0f) < 0.06f && gyroMag < 1.5f) {
    if (stillSinceMs == 0) stillSinceMs = millis();
    stationary = (millis() - stillSinceMs) > 500;
  } else {
    stillSinceMs = 0;
    stationary = false;
  }

  moving = instantMotion || !stationary;
}

void handleWebSocketEvent(WStype_t type, uint8_t* payload, size_t length) {
  switch (type) {
    case WStype_CONNECTED:
      Serial.println("Connected to Mac dashboard server.");
      break;

    case WStype_DISCONNECTED:
      Serial.println("Disconnected from Mac dashboard server.");
      break;

    case WStype_TEXT: {
      String command;
      for (size_t i = 0; i < length; i++) command += (char)payload[i];
      command.trim();
      if (command == "ZERO") {
        resetZero();
      } else if (command == "CALIBRATE") {
        calibrateGyro(500);
        resetZero();
      }
      break;
    }

    case WStype_ERROR:
      Serial.println("WebSocket error.");
      break;

    default:
      break;
  }
}

// ---- ONLY THIS FUNCTION WAS CHANGED (Wi-Fi fix) ----
void connectWiFi() {
  WiFi.persistent(false);
  WiFi.mode(WIFI_AP);
  WiFi.softAP(AP_SSID, AP_PASSWORD, 1, 0, 4);
  delay(500);
  Serial.println("Access point started.");
  Serial.print("Network name: ");
  Serial.println(AP_SSID);
  Serial.print("ESP32 IP: ");
  Serial.println(WiFi.softAPIP());
}

void sendTelemetry() {
  char json[256];
  float relativePitch = pitchOut - pitchZero;
  float relativeRoll = rollOut - rollZero;

  snprintf(json, sizeof(json),
    "{\"type\":\"data\",\"t\":%lu,\"pitch\":%.3f,\"roll\":%.3f,"
    "\"gyro\":%.3f,\"move\":%s,\"stationary\":%s,"
    "\"vib\":%s,\"accel_rms\":%.4f}",
    (unsigned long)millis(),
    relativePitch, relativeRoll,
    sqrtf(gyroXBias*gyroXBias + gyroYBias*gyroYBias),
    moving ? "true" : "false",
    stationary ? "true" : "false",
    vibration ? "true" : "false",
    accelRms
  );

  if (webSocket.isConnected()) webSocket.sendTXT(json);
}

void setup() {
  Serial.begin(115200);
  delay(800);
  Serial.println("\nDIGITAL INCLINOMETER V3");

  Wire.begin(SDA_PIN, SCL_PIN);
  Wire.setClock(100000);

  // Wake MPU6050 and configure 100 Hz sample rate / DLPF.
  if (!writeRegister(0x6B, 0x00)) {
    Serial.println("MPU6050 not found at 0x68. Check wiring.");
    while (true) delay(1000);
  }
  delay(100);
  writeRegister(0x19, 9);    // 1 kHz / (1 + 9) = 100 Hz
  writeRegister(0x1A, 0x03); // DLPF
  writeRegister(0x1B, 0x00); // +/-250 dps
  writeRegister(0x1C, 0x00); // +/-2g

  SensorSample test;
  if (!readMPU(test)) {
    Serial.println("MPU6050 detected but data read failed.");
    while (true) delay(1000);
  }

  calibrateGyro(500);
  connectWiFi();

  webSocket.begin(SERVER_HOST, SERVER_PORT, WS_PATH);
  webSocket.onEvent(handleWebSocketEvent);
  webSocket.setReconnectInterval(3000);
  webSocket.enableHeartbeat(15000, 3000, 2);

  lastSampleUs = micros();
  Serial.println("Inclinometer running. Dashboard server: http://192.168.0.103:8000");
}

void loop() {
  webSocket.loop();

  if (false && millis() - lastWifiCheckMs > 5000) {
    lastWifiCheckMs = millis();
    connectWiFi();
  }

  uint32_t nowUs = micros();
  if ((uint32_t)(nowUs - lastSampleUs) >= SAMPLE_US) {
    float dt = (nowUs - lastSampleUs) / 1000000.0f;
    lastSampleUs = nowUs;

    SensorSample s;
    if (readMPU(s)) {
      float accPitch, accRoll;
      calculateAccelAngles(s, accPitch, accRoll);

      float gyroRollRate = s.gx - gyroXBias;
      float gyroPitchRate = s.gy - gyroYBias;

      pitch = COMP_ALPHA * (pitch + gyroPitchRate * dt)
              + (1.0f - COMP_ALPHA) * accPitch;
      roll = COMP_ALPHA * (roll + gyroRollRate * dt)
             + (1.0f - COMP_ALPHA) * accRoll;

      pitchOut += OUTPUT_ALPHA * (pitch - pitchOut);
      rollOut += OUTPUT_ALPHA * (roll - rollOut);

      updateMotion(s);
    }
  }

  if (millis() - lastSendMs >= 50) { // 20 telemetry updates/sec
    lastSendMs = millis();
    sendTelemetry();
  }

  // ---- TEMPORARY DIAGNOSTIC: repeat reachability test every 10 s ----
  static uint32_t lastDiagMs = 0;
  if (WiFi.softAPgetStationNum() > 0 && millis() - lastDiagMs >= 10000) {
    lastDiagMs = millis();
    WiFiClient t;
    bool ok = t.connect(SERVER_HOST, SERVER_PORT, 3000);
    Serial.printf(">>> DIAG: devices joined %d | TCP to %s:%u = %s\n",
                  WiFi.softAPgetStationNum(), SERVER_HOST, (unsigned)SERVER_PORT,
                  ok ? "SUCCESS" : "FAILED");
    if (ok) t.stop();
  }
  // ---- END DIAGNOSTIC ----

  if (millis() - lastPrintMs >= 1000) {
    lastPrintMs = millis();
    Serial.printf("Pitch %.2f | Roll %.2f | WiFi %s | WS %s\n",
      pitchOut - pitchZero, rollOut - rollZero,
      WiFi.softAPgetStationNum() > 0 ? "OK" : "NO CLIENT",
      webSocket.isConnected() ? "OK" : "WAIT");
  }
}