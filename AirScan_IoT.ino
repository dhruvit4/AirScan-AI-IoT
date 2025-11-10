#include <WiFi.h>
#include <HTTPClient.h>
#include <ArduinoJson.h>
#include <EEPROM.h>
#include <math.h>
#include "DHT.h"

// ------------------ WiFi ------------------
const char* ssid = "Dhruvit";
const char* password = "Day27490";
const char* serverName = "http://172.27.84.53:5000/predict"; // Flask /predict

// ------------------ Pin Configuration ------------------
#define MQ2_PIN     32
#define MQ9_PIN     35
#define MQ135_PIN   34
#define NO2_PIN     33

#define DHTPIN      5
#define DHTTYPE     DHT22

#define RED_LED_PIN     13
#define GREEN_LED_PIN   14
#define RELAY_PIN       26

// ------------------ Constants ------------------
#define DIV_FACTOR  1.5
#define RL_KOHM     10.0
#define CALIBRATION_SAMPLES 100

#define CLEAN_AIR_FACTOR_MQ2   9.83
#define CLEAN_AIR_FACTOR_MQ9   9.6
#define CLEAN_AIR_FACTOR_MQ135 3.6

#define ADDR_MQ2    0
#define ADDR_MQ9    4
#define ADDR_MQ135  8

// ------------------ Structures ------------------
struct GasCurve { float m; float b; };
GasCurve MQ2_curve   = {-0.35, -0.45};
GasCurve MQ9_curve   = {-0.35, -0.40};
GasCurve MQ135_curve = {-0.42,  0.32};

float R0_MQ2, R0_MQ9, R0_MQ135;

DHT dht(DHTPIN, DHTTYPE);

// ------------------ Helper Functions ------------------
float readSensorVoltage(int pin) {
  float v_adc = analogRead(pin) * (3.3 / 4095.0);
  return v_adc * DIV_FACTOR;
}

float calculateRs(float v_sensor) {
  if (v_sensor <= 0.0 || v_sensor >= 3.3) return -1.0;
  return RL_KOHM * ((3.3 / v_sensor) - 1.0);
}

float getPPM(float ratio, GasCurve curve) {
  float log_ppm = (log10(ratio) - curve.b) / curve.m;
  return pow(10, log_ppm);
}

void saveR0(float r0, int addr) { EEPROM.put(addr, r0); EEPROM.commit(); }

float readR0(int addr) {
  float value; EEPROM.get(addr, value);
  if (isnan(value) || value <= 0.1 || value > 100.0) value = 10.0;
  return value;
}

float calibrateSensor(int pin, float cleanAirFactor) {
  float sum = 0;
  for (int i = 0; i < CALIBRATION_SAMPLES; i++) {
    float v_sensor = readSensorVoltage(pin);
    float rs = calculateRs(v_sensor);
    sum += rs; delay(50);
  }
  float avgRs = sum / CALIBRATION_SAMPLES;
  return avgRs / cleanAirFactor;
}

float readNO2Voltage() {
  const int samples = 10;
  unsigned long sum = 0;
  for (int i = 0; i < samples; i++) {
    sum += analogRead(NO2_PIN);
    delay(20);
  }
  float avg = sum / (float)samples;
  return (avg / 4095.0) * 3.3;
}

float estimateNO2ppm(float voltage) {
  if (voltage < 0.05) return 0.0;
  return (voltage - 0.05) * (50.0 / 0.95);
}

// ------------------ Setup ------------------
void setup() {
  Serial.begin(115200);
  EEPROM.begin(64);
  delay(1000);

  Serial.println("\n🧠 Starting Air Quality + Flask Integration");

  pinMode(RED_LED_PIN, OUTPUT);
  pinMode(GREEN_LED_PIN, OUTPUT);
  pinMode(RELAY_PIN, OUTPUT);

  digitalWrite(RED_LED_PIN, LOW);
  digitalWrite(GREEN_LED_PIN, HIGH);
  digitalWrite(RELAY_PIN, LOW);

  // Load calibration
  R0_MQ2 = readR0(ADDR_MQ2);
  R0_MQ9 = readR0(ADDR_MQ9);
  R0_MQ135 = readR0(ADDR_MQ135);

  dht.begin();
  analogSetPinAttenuation(NO2_PIN, ADC_11db);

  // WiFi connection
  WiFi.begin(ssid, password);
  Serial.print("Connecting to WiFi");
  while (WiFi.status() != WL_CONNECTED) { delay(500); Serial.print("."); }
  Serial.println("\n✅ Connected! IP: " + WiFi.localIP().toString());
}

// ------------------ Main Loop ------------------
void loop() {
  // MQ sensors
  float v2 = readSensorVoltage(MQ2_PIN);
  float v9 = readSensorVoltage(MQ9_PIN);
  float v135 = readSensorVoltage(MQ135_PIN);

  float rs2 = calculateRs(v2);
  float rs9 = calculateRs(v9);
  float rs135 = calculateRs(v135);

  float ratio2 = rs2 / R0_MQ2;
  float ratio9 = rs9 / R0_MQ9;
  float ratio135 = rs135 / R0_MQ135;

  float ppm2 = getPPM(ratio2, MQ2_curve);
  float ppm9 = getPPM(ratio9, MQ9_curve);
  float ppm135 = getPPM(ratio135, MQ135_curve);

  float no2V = readNO2Voltage();
  float no2ppm = estimateNO2ppm(no2V);

  float hum = dht.readHumidity();
  float temp = dht.readTemperature();

  if (isnan(hum) || isnan(temp)) {
    Serial.println("⚠ DHT22 read error!");
    delay(3000);
    return;
  }

  // Display sensor data
  Serial.printf("🌡 %.2f°C 💧 %.2f%% | MQ2=%.2f MQ9=%.2f MQ135=%.2f NO2=%.2f\n",
                temp, hum, ppm2, ppm9, ppm135, no2ppm);

  if (WiFi.status() == WL_CONNECTED) {
    HTTPClient http;
    http.begin(serverName);
    http.addHeader("Content-Type", "application/json");

    // JSON data for Flask /predict
    StaticJsonDocument<256> doc;
    doc["temperature"] = temp;
    doc["humidity"] = hum;
    doc["mq2"] = ppm2;
    doc["mq9"] = ppm9;
    doc["mq135"] = ppm135;
    doc["no2"] = no2ppm;

    String requestBody;
    serializeJson(doc, requestBody);

    int httpResponseCode = http.POST(requestBody);

    if (httpResponseCode > 0) {
      String response = http.getString();

      // Parse JSON response from Flask
      StaticJsonDocument<256> resDoc;
      DeserializationError error = deserializeJson(resDoc, response);

      if (!error) {
        float aqi = resDoc["aqi"] | 0.0;
        const char* qualityC = resDoc["quality"] | "";
        float prediction = resDoc["prediction"] | 0.0;

        Serial.printf("📨 Prediction: %.4f | AQI: %.1f | Quality: %s\n",
                      prediction, aqi, qualityC);

        // LED / Relay logic based on AQI (kept as-is)
        if (aqi > 150) {          // Poor air
          digitalWrite(RED_LED_PIN, LOW);
          digitalWrite(GREEN_LED_PIN, HIGH);
          digitalWrite(RELAY_PIN, HIGH);
        } else {                  // Good or Moderate
          digitalWrite(RED_LED_PIN, HIGH);
          digitalWrite(GREEN_LED_PIN, LOW);
          digitalWrite(RELAY_PIN, LOW);
        }
      } else {
        Serial.println("⚠ JSON parse error in response!");
      }
    } else {
      Serial.printf("❌ POST error: %s\n", http.errorToString(httpResponseCode).c_str());
    }

    http.end();
  }

  delay(15000); // every 15 sec
}