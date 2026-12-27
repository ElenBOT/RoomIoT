#!/usr/bin/env python3
"""RoomIoT MQTT publisher - reference example (standard library only).

A remote node publishes two topics per sensor to the RoomIoT MQTT broker (Mosquitto):

  <topic>/meta   retained descriptor, published once at start and after every reconnect:
                 {"schema_version": 1, "sensor_id": "dht11", "driver_id": "dht11", "model": "DHT11",
                  "name": "DHT11 (sensor-host.example)", "transport": "mqtt", "sampling_interval_s": 60,
                  "readings": ["temp", "hum"], "node": "sensor-host.example"}
  <topic>        data, one flat JSON object per sample whose keys are the driver reading keys:
                 {"temp": 21.7, "hum": 47.0}        (optional "ts": unix seconds)

<topic> defaults to roomiot/sensors/<sensor_id>. RoomIoT subscribes, writes each message into the
sensor pipeline (derived readings, history) and marks the sensor Disconnected when nothing arrives
within its offline timeout.

This example reads temperature and humidity from a local HTTP JSON endpoint
(http://127.0.0.1:8080/api/current -> {"reading": {"temp": .., "hum": ..}}). Replace read_sample()
with your own sensor code when porting to an MCU (ESP32: PubSubClient / esp-mqtt, publish the
descriptor with retain=true in the connect callback).

This file is standalone and can be copied to another machine by itself. For a reusable client,
see clients/python/roomiot_pub.py and clients/python/example.py.

Usage:
  python3 publisher.py --broker broker.example.local --sensor-id dht11 --interval 60
"""
import argparse
import json
import socket
import struct
import sys
import time
import urllib.request


# ---------------------------------------------------------------- minimal MQTT 3.1.1 client
def _rl(n):
    out = bytearray()
    while True:
        b, n = n % 128, n // 128
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def _s(text):
    b = text.encode("utf-8")
    return struct.pack("!H", len(b)) + b


class Mqtt:
    def __init__(self, host, port, client_id, keepalive=60):
        self.host, self.port, self.client_id, self.keepalive = host, int(port), client_id, keepalive
        self.sock = None

    def connect(self, timeout=10):
        self.close()
        s = socket.create_connection((self.host, self.port), timeout=timeout)
        body = _s("MQTT") + bytes([4, 0x02, self.keepalive >> 8, self.keepalive & 0xFF]) + _s(self.client_id)
        s.sendall(bytes([0x10]) + _rl(len(body)) + body)
        ack = s.recv(4)
        if len(ack) < 4 or ack[0] != 0x20 or ack[3] != 0:
            s.close()
            raise OSError("broker refused connection: %r" % (ack,))
        self.sock = s

    def publish(self, topic, payload, retain=False):
        if isinstance(payload, (dict, list)):
            payload = json.dumps(payload, separators=(",", ":"))
        if isinstance(payload, str):
            payload = payload.encode("utf-8")
        body = _s(topic) + payload
        self.sock.sendall(bytes([0x30 | (1 if retain else 0)]) + _rl(len(body)) + body)

    def ping(self):
        self.sock.sendall(b"\xc0\x00")

    def close(self):
        if self.sock:
            try:
                self.sock.close()
            except OSError:
                pass
        self.sock = None


# ---------------------------------------------------------------- sample source
def read_sample(url, timeout=5):
    """Return {"temp": .., "hum": ..} from a local JSON endpoint, or None if it has no valid reading."""
    with urllib.request.urlopen(url, timeout=timeout) as r:
        j = json.load(r)
    if j.get("error") not in (None, ""):
        return None
    rd = j.get("reading") if isinstance(j.get("reading"), dict) else j
    out = {}
    for k in ("temp", "hum"):
        v = rd.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            out[k] = v
    return out or None


def log(msg):
    sys.stdout.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    sys.stdout.flush()


def main():
    ap = argparse.ArgumentParser(description="RoomIoT MQTT publisher example")
    ap.add_argument("--broker", default="broker.example.local")
    ap.add_argument("--port", type=int, default=1883)
    ap.add_argument("--sensor-id", default="dht11")
    ap.add_argument("--topic", default=None, help="default roomiot/sensors/<sensor-id>")
    ap.add_argument("--interval", type=float, default=60, help="seconds between publishes (reported in /meta)")
    ap.add_argument("--source", default="http://127.0.0.1:8080/api/current")
    ap.add_argument("--node", default="sensor-host.example")
    ap.add_argument("--model", default="DHT11")
    a = ap.parse_args()
    topic = a.topic or "roomiot/sensors/%s" % a.sensor_id
    meta = {"schema_version": 1, "sensor_id": a.sensor_id, "driver_id": a.sensor_id, "model": a.model,
            "name": "%s (%s)" % (a.model, a.node), "transport": "mqtt",
            "sampling_interval_s": int(a.interval) if float(a.interval).is_integer() else a.interval,
            "readings": ["temp", "hum"], "node": a.node}
    cli = Mqtt(a.broker, a.port, "roomiot-pub-%s-%s" % (a.node, a.sensor_id))
    backoff = 2
    while True:
        try:
            cli.connect()
            cli.publish(topic + "/meta", meta, retain=True)
            log("connected to %s:%d, descriptor retained on %s/meta" % (a.broker, a.port, topic))
            backoff = 2
            while True:
                started = time.time()
                try:
                    sample = read_sample(a.source)
                except Exception as e:  # noqa: BLE001
                    sample = None
                    log("source read failed: %s" % e)
                if sample:
                    cli.publish(topic, sample)
                    log("published %s %s" % (topic, json.dumps(sample, separators=(",", ":"))))
                else:
                    log("no valid reading; nothing published")
                # ping keeps the connection alive when the interval is long
                wait = a.interval - (time.time() - started)
                while wait > 0:
                    time.sleep(min(wait, 30))
                    cli.ping()
                    wait = a.interval - (time.time() - started)
        except OSError as e:
            cli.close()
            log("broker connection failed: %s; retry in %d s" % (e, backoff))
            time.sleep(backoff)
            backoff = min(backoff * 2, 60)


if __name__ == "__main__":
    main()
