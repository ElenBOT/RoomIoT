# RoomIoT Arduino / ESP32 publisher

Header-only library built on [PubSubClient](https://github.com/knolleary/pubsubclient).
It does not require ArduinoJson.

## Install

- **Arduino IDE:** copy the `RoomIoTPublisher` folder into your Arduino `libraries` folder, or zip
  the folder and use **Sketch > Include Library > Add .ZIP Library**. Install **PubSubClient** from
  the Library Manager.
- **PlatformIO:** copy the folder into your project's `lib/` directory. The examples also need
  PubSubClient (`knolleary/PubSubClient`), and for DHT11, Adafruit DHT sensor library and
  Adafruit Unified Sensor.

## Usage

```cpp
#include <RoomIoTPublisher.h>

RoomIoTPublisher publisher(mqtt, "roomiot/sensors/dht11", 60, "bedroom-esp32");

// After mqtt.connect() succeeds, and after every reconnect:
publisher.begin();

// Whenever you want to send a reading:
RoomIoTPayload payload;
payload.add("temp", 22.4, 2).add("hum", 51.0, 1);
publisher.publish(payload);
```

| Method | Behavior |
|---|---|
| `begin()` | Publish the retained descriptor; call after every MQTT connection |
| `publish(payload)` | Publish a `RoomIoTPayload`; returns false without sending if the payload is invalid |
| `publishJson(json)` | Publish a raw JSON string |
| `setDriverId(id)` | Optional descriptor field; call before `begin()` |
| `shouldSample(nowMs)` | Optional timer; true on the first call and then once per interval |
| `resetTimer(nowMs)` | Restart the optional timer |

`RoomIoTPayload` uses a fixed 192-byte buffer. Use `RoomIoTPayloadBuffer<384>` for a larger one.
`add()` accepts numbers, booleans, strings and `nullptr`; RoomIoT readings must be finite numbers.
NaN, infinity or overflow makes `ok()` false. Call `clear()` to reuse the payload.

Topics can be up to 122 bytes. Node names and driver IDs can be up to 80 bytes; the constructor
copies these strings. The sampling interval must be from 1 to 86400 seconds.

PubSubClient's default packet buffer is 256 bytes. Call `mqtt.setBufferSize(512)` as the examples do.
The caller manages Wi-Fi, the MQTT connection and `mqtt.loop()`. If several FreeRTOS tasks share one
PubSubClient, protect access with a mutex.

## Examples

- [esp32_dht11](examples/esp32_dht11/esp32_dht11.ino): always-on Wi-Fi, reconnects automatically and
  samples with `shouldSample(millis())`.
- [esp32_dht11_deepsleep](examples/esp32_dht11_deepsleep/esp32_dht11_deepsleep.ino): wakes, reads,
  publishes and enters deep sleep. Set RoomIoT's offline timeout to match the longer interval.

Both examples read the DHT11 on GPIO 4. Edit the Wi-Fi, broker and topic settings before flashing.
Each board uses a client ID derived from its MAC address.

See the [MQTT protocol](../../../docs/mqtt-protocol.md).
