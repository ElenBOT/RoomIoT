# MQTT protocol for remote nodes

A remote node (an MCU or another Linux board) publishes sensor readings to the MQTT broker used by
RoomIoT. In RoomIoT, add the sensor, select **MQTT** under **2. Communication**, and use the topic
shown there. The default topic is `roomiot/sensors/<sensor_id>`, for example `roomiot/sensors/dht11`.
The sensor instance must be enabled; RoomIoT ignores messages for disabled instances.

## Connection

| Setting | Value |
|---|---|
| Protocol | MQTT 3.1.1 over TCP |
| Broker | The RoomIoT host, for example `roomiot.local` or the broker IP address |
| Port | `1883` by default (plain TCP, no TLS) |
| QoS | 1 for `<topic>/meta` and `<topic>/availability`; 0 for `<topic>` telemetry |
| Client ID | Unique per connected client |
| Authentication | Optional username and password (`ROOMIOT_MQTT_USER` / `ROOMIOT_MQTT_PASS` on subscriber) |

The broker must be reachable from the remote node. Use plain MQTT only on a trusted network.

Each sensor uses up to three topics:

| Topic | Retain | QoS | Content |
|---|---|---|---|
| `<topic>/meta` | `true` | 1 | Descriptor, published when the node connects and after every reconnect |
| `<topic>/availability` | `true` | 0 or 1 | Optional LWT availability: `"online"` on connect, `"offline"` via MQTT Last Will on unexpected disconnect |
| `<topic>` | `false` | 0 | One reading per message |

All payloads are UTF-8 JSON objects. Publish the descriptor first.

## Descriptor: `<topic>/meta`

```json
{"schema_version": 1, "node": "bedroom-esp32", "sampling_interval_s": 60, "driver_id": "dht11", "transport": "mqtt"}
```

RoomIoT (`roomiot/mqttsub.py`) keeps only the following fields. All are optional for the subscriber,
but a node should send `sampling_interval_s` and `node`.

| Field | Type | Meaning |
|---|---|---|
| `sampling_interval_s` | number | Expected seconds between readings, greater than 0 and at most 86400 |
| `node` | string or number | Name of the publishing device, shown in the web UI |
| `driver_id` | string or number | Driver identifier, for example `dht11`; informational |
| `transport` | string or number | Use `"mqtt"`; informational |
| `schema_version` | string or number | Use `1` |
| `sensor_id` | string or number | Sensor instance identifier; informational |
| `model`, `name`, `firmware` | string or number | Additional descriptive information |
| `readings` | array of strings | Raw reading keys, for example `["temp", "hum"]` |

Descriptor strings are truncated to 80 characters. `readings` keeps at most 32 strings, each
truncated to 24 characters. RoomIoT adds `received_at` when it stores the descriptor.

Unknown fields are ignored. In particular, the descriptor field is **`transport`**, not `protocol`:
`protocol` is a field of the driver manifest and is ignored in MQTT metadata.

The topic, not the descriptor, determines which sensor receives the data. A descriptor does not
create a sensor or change its driver.

Because the descriptor is retained, RoomIoT receives the latest one when it starts or subscribes.
Each descriptor replaces the previous one. To remove a retained descriptor, publish an empty
retained payload to `<topic>/meta`:

```sh
mosquitto_pub -h roomiot.local -p 1883 -q 0 -t roomiot/sensors/dht11/meta -r -n
```

## Telemetry: `<topic>`

```json
{"temp": 22.4, "hum": 51.0}
```

Send a flat JSON object whose keys are the raw reading keys in the driver manifest
(`drivers/<driver>/manifest.json`, `readings`), also shown under **5. Specifications** in the web UI.
Values must be finite JSON numbers. Booleans, strings, nulls and nested objects are not accepted as
readings. Unknown keys are ignored. A partial set is accepted if at least one expected reading is
valid. If the payload is not a JSON object or contains no valid expected reading, RoomIoT marks the
sensor Disconnected.

An optional `ts` field gives the sample time as Unix seconds. If it is missing or invalid, RoomIoT
uses the arrival time. Nodes without a synchronized clock should omit it.

Do not retain telemetry, so that an old reading is not replayed as a new one when RoomIoT subscribes.
RoomIoT does not send commands back to the node.

## Sampling interval

RoomIoT shows `sampling_interval_s` from the descriptor as the sensor's **Sampling interval**.
For MQTT sensors this value is read-only in the web UI: the node controls when it samples.
If the descriptor has no valid interval, RoomIoT shows the driver default. To change the interval,
change it on the node and republish the retained descriptor.

RoomIoT separately records the time between consecutive readings as the last observed interval.

## Offline detection

RoomIoT marks a sensor **Disconnected** when no valid telemetry has arrived within its offline
timeout. The watcher checks approximately every 5 seconds. A sensor is also Disconnected before its
first reading.

The default timeout is `max(180, 3 x interval)` seconds, where `interval` is the sensor's configured
interval in RoomIoT (normally the driver default). **The interval reported in `<topic>/meta` changes
the displayed sampling interval, but does not change the offline timeout.** If a node publishes
less often, for example a deep-sleep node every 300 seconds, set the sensor's offline timeout in
RoomIoT to a larger value, such as 900 seconds. The allowed custom timeout is a whole number from
5 to 86400 seconds.

Descriptor messages and MQTT keepalive packets do not reset the offline timeout. The next valid
reading returns the sensor to **Working**. Closing the MQTT connection cleanly before deep sleep
does not trigger the Last Will and does not immediately mark the sensor Disconnected.

### Instant offline detection (LWT: `<topic>/availability`)

Always-on nodes can configure an MQTT Last Will and Testament (LWT) on `<topic>/availability` with
retained payload `"offline"`, and publish retained `"online"` on connect. When the broker detects
an unexpected disconnect and delivers `"offline"`, RoomIoT immediately marks the sensor
**Disconnected** without waiting for the offline timeout. When `"online"` or a fresh valid reading
arrives, the offline flag is cleared.

## Publishing modes

- **User-driven:** call `begin()` and then `publish()` whenever your program decides to send a
  reading. This suits deep sleep, RTOS tasks and event-driven sensors. For event-driven sensors,
  send a heartbeat often enough to stay within the offline timeout.
- **Periodic helper:** Python `run_every(interval_s, read_fn)` runs a loop for always-on boards.
  Arduino `shouldSample(millis())` is a non-blocking timer for `loop()`. Both are optional.

Clients: [Python](../clients/python/README.md), [Arduino / ESP32](../clients/arduino/RoomIoTPublisher/README.md).
`examples/mqtt_publisher/publisher.py` is a standalone reference publisher.
`mosquitto_pub` can also send test messages:

```sh
mosquitto_pub -h roomiot.local -p 1883 -q 0 -r -t roomiot/sensors/dht11/meta \
  -m '{"node":"test-node","sampling_interval_s":60}'
mosquitto_pub -h roomiot.local -p 1883 -q 0 -t roomiot/sensors/dht11 \
  -m '{"temp":22.4,"hum":51.0}'
```
