# RoomIoT Python publisher

`roomiot_pub.py` is a single-file MQTT 3.1.1 publisher using only the Python standard library.
Copy it next to your program.

```python
from roomiot_pub import RoomIoTPublisher

with RoomIoTPublisher("roomiot.local", "roomiot/sensors/dht11",
                      sampling_interval_s=60, node="bedroom") as pub:
    pub.publish({"temp": 22.4, "hum": 51.0})
```

| Method | Behavior |
|---|---|
| `begin()` | Connect or reconnect and publish the retained descriptor to `<topic>/meta` |
| `publish(readings)` | Publish a dict to `<topic>`; reconnect and republish the descriptor if the connection was lost |
| `run_every(interval_s, read_fn)` | Optional blocking loop; return `None` from `read_fn` to skip a sample; Ctrl+C stops it |
| `loop()` | Maintain keepalive while a manually controlled connection is idle |
| `close()` | Send MQTT DISCONNECT and close the socket |

The constructor is:

```python
RoomIoTPublisher(host, topic, port=1883, sampling_interval_s=None, node=None, client_id=None,
                 username=None, password=None, keepalive=60, timeout=5.0, *, metadata=None)
```

`node` defaults to the host name. `metadata` accepts additional descriptor fields, for example
`metadata={"driver_id": "dht11", "readings": ["temp", "hum"]}`.

Manual calls raise `OSError` (including connection errors and timeouts) if the broker cannot be
reached. Invalid readings raise `TypeError` or `ValueError`. There is no background thread.
If you publish manually less often than `keepalive` seconds, call `loop()` periodically, or let the
next `publish()` reconnect. The periodic loop handles keepalive and retries automatically.

## Examples

From the repository root:

```sh
python3 clients/python/example.py --broker roomiot.local --interval 60
python3 clients/python/example.py --broker roomiot.local --once
```

This example sends simulated readings. Replace `read_sensor()` with your own sensor code.

The [standalone example](../../examples/mqtt_publisher/publisher.py) forwards readings from a
local HTTP endpoint and can be copied to another machine by itself.

See the [MQTT protocol](../../docs/mqtt-protocol.md).
