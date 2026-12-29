// Always-on ESP32 + DHT11. Libraries: PubSubClient, DHT sensor library (Adafruit),
// Adafruit Unified Sensor.
#include <WiFi.h>
#include <PubSubClient.h>
#include <DHT.h>
#include <RoomIoTPublisher.h>

const char* WIFI_SSID = "YOUR_WIFI_SSID";
const char* WIFI_PASSWORD = "YOUR_WIFI_PASSWORD";
const char* MQTT_HOST = "roomiot.local";  // or the broker IP address
const uint16_t MQTT_PORT = 1883;
const char* MQTT_USER = nullptr;          // set both if the broker requires a login
const char* MQTT_PASSWORD = nullptr;

const char* TOPIC = "roomiot/sensors/dht11";  // must match the sensor's topic in RoomIoT
const uint32_t INTERVAL_S = 60;

const int DHT_PIN = 4;
DHT dht(DHT_PIN, DHT11);
WiFiClient net;
PubSubClient mqtt(net);
RoomIoTPublisher publisher(mqtt, TOPIC, INTERVAL_S, "bedroom-esp32");

char clientId[32];
unsigned long lastWifiAttempt = 0;
unsigned long lastMqttAttempt = 0;
bool mqttAttempted = false;

void setup() {
  Serial.begin(115200);
  dht.begin();
  snprintf(clientId, sizeof(clientId), "roomiot-%012llX", (unsigned long long)ESP.getEfuseMac());
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  lastWifiAttempt = millis();
  mqtt.setServer(MQTT_HOST, MQTT_PORT);
  mqtt.setBufferSize(512);
  publisher.setDriverId("dht11");
}

void maintainConnection() {
  unsigned long now = millis();
  if (WiFi.status() != WL_CONNECTED) {
    if (now - lastWifiAttempt >= 10000UL) {
      lastWifiAttempt = now;
      WiFi.disconnect();
      WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
    }
    return;
  }
  if (!mqtt.connected() && (!mqttAttempted || now - lastMqttAttempt >= 5000UL)) {
    mqttAttempted = true;
    lastMqttAttempt = now;
    bool ok = MQTT_USER ? mqtt.connect(clientId, MQTT_USER, MQTT_PASSWORD) : mqtt.connect(clientId);
    if (ok && publisher.begin()) {
      Serial.println("MQTT connected; descriptor published");
    } else {
      Serial.println("MQTT connection or descriptor publish failed");
      mqtt.disconnect();
    }
  }
}

void loop() {
  maintainConnection();
  mqtt.loop();

  if (publisher.shouldSample(millis())) {
    if (!mqtt.connected()) {
      Serial.println("Not connected; sample skipped");
      return;
    }
    float t = dht.readTemperature();
    float h = dht.readHumidity();
    if (isnan(t) || isnan(h)) {
      Serial.println("DHT11 read failed");
      return;
    }
    RoomIoTPayload payload;
    payload.add("temp", t, 2).add("hum", h, 1);
    Serial.println(publisher.publish(payload) ? payload.c_str() : "Publish failed");
  }
}
