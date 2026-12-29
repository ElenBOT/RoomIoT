// Battery-powered ESP32 + DHT11: wake, read, publish, sleep.
// Libraries: PubSubClient, DHT sensor library (Adafruit), Adafruit Unified Sensor.
#include <WiFi.h>
#include <PubSubClient.h>
#include <DHT.h>
#include <RoomIoTPublisher.h>

const char* WIFI_SSID = "YOUR_WIFI_SSID";
const char* WIFI_PASSWORD = "YOUR_WIFI_PASSWORD";
const char* MQTT_HOST = "roomiot.local";  // or the broker IP address
const uint16_t MQTT_PORT = 1883;
const char* MQTT_USER = nullptr;
const char* MQTT_PASSWORD = nullptr;

const char* TOPIC = "roomiot/sensors/dht11";
const uint32_t INTERVAL_S = 300;  // set RoomIoT's offline timeout above this (for example 900 s)

const int DHT_PIN = 4;
DHT dht(DHT_PIN, DHT11);
WiFiClient net;
PubSubClient mqtt(net);
RoomIoTPublisher publisher(mqtt, TOPIC, INTERVAL_S, "bedroom-esp32");

void sleepNow() {
  if (mqtt.connected()) mqtt.disconnect();
  WiFi.disconnect(true);
  WiFi.mode(WIFI_OFF);
  Serial.flush();
  esp_deep_sleep((uint64_t)INTERVAL_S * 1000000ULL);
}

void setup() {
  Serial.begin(115200);
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);

  dht.begin();
  delay(2000);  // DHT11 needs time after power-up
  float t = dht.readTemperature();
  float h = dht.readHumidity();
  if (isnan(t) || isnan(h)) {
    Serial.println("DHT11 read failed");
    sleepNow();
  }

  unsigned long start = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - start < 15000UL) delay(100);
  if (WiFi.status() != WL_CONNECTED) {
    Serial.println("Wi-Fi connection timed out");
    sleepNow();
  }

  char clientId[32];
  snprintf(clientId, sizeof(clientId), "roomiot-%012llX", (unsigned long long)ESP.getEfuseMac());
  mqtt.setServer(MQTT_HOST, MQTT_PORT);
  mqtt.setBufferSize(512);
  publisher.setDriverId("dht11");

  bool connected = MQTT_USER ? mqtt.connect(clientId, MQTT_USER, MQTT_PASSWORD) : mqtt.connect(clientId);
  if (connected && publisher.begin()) {
    RoomIoTPayload payload;
    payload.add("temp", t, 2).add("hum", h, 1);
    Serial.println(publisher.publish(payload) ? payload.c_str() : "Publish failed");
  } else {
    Serial.println("MQTT connection or descriptor publish failed");
  }
  sleepNow();
}

void loop() {
  // Not used: every wake starts again in setup().
}
