"""RoomIoT MQTT 3.1.1 publisher. Single file, Python standard library only.

Copy this file next to your program, then:

    from roomiot_pub import RoomIoTPublisher

    pub = RoomIoTPublisher("roomiot.local", "roomiot/sensors/dht11", sampling_interval_s=60, node="bedroom")
    pub.begin()
    pub.publish({"temp": 22.4, "hum": 51.0})
    pub.close()

See docs/mqtt-protocol.md in the RoomIoT repository for the protocol.
"""
import json
import logging
import math
import select
import socket
import struct
import threading
import time
import uuid

__all__ = ["RoomIoTPublisher"]
log = logging.getLogger(__name__)


def _remaining_length(n):
    if n > 268435455:
        raise ValueError("MQTT packet is too large")
    out = bytearray()
    while True:
        b, n = n % 128, n // 128
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def _bytes(b):
    if len(b) > 65535:
        raise ValueError("MQTT field is too long")
    return struct.pack("!H", len(b)) + b


def _string(text):
    if not isinstance(text, str) or "\x00" in text:
        raise ValueError("MQTT strings must be text without NUL characters")
    return _bytes(text.encode("utf-8"))


def _packet(header, body=b""):
    return bytes([header]) + _remaining_length(len(body)) + body


def _json(obj):
    return json.dumps(obj, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _interval(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) \
            or not 0 < value <= 86400:
        raise ValueError("interval must be a number of seconds greater than 0 and at most 86400")
    return int(value) if float(value).is_integer() else value


class RoomIoTPublisher:
    """Publisher for one sensor. There is no background thread; the caller controls timing."""

    def __init__(self, host, topic, port=1883, sampling_interval_s=None, node=None, client_id=None,
                 username=None, password=None, keepalive=60, timeout=5.0, *, metadata=None,
                 lwt=True, meta_qos=1):
        if not isinstance(topic, str) or not topic or "+" in topic or "#" in topic:
            raise ValueError("topic must be a non-empty MQTT topic without wildcards")
        _string(topic + "/availability")
        if meta_qos not in (0, 1):
            raise ValueError("meta_qos must be 0 or 1")
        if isinstance(keepalive, bool) or not isinstance(keepalive, int) or not 0 <= keepalive <= 65535:
            raise ValueError("keepalive must be an integer from 0 to 65535")
        if password is not None and username is None:
            raise ValueError("a password requires a username in MQTT 3.1.1")
        self.host = host
        self.topic = topic
        self.port = int(port)
        self.sampling_interval_s = None if sampling_interval_s is None else _interval(sampling_interval_s)
        self.node = socket.gethostname() if node is None else node
        self.client_id = client_id or "roomiot-" + uuid.uuid4().hex[:12]
        self.username = username
        self.password = password
        self.keepalive = keepalive
        self.timeout = timeout
        self.metadata = dict(metadata or {})
        self.lwt = bool(lwt)
        self.meta_qos = int(meta_qos)
        self._pid = 0
        self._sock = None
        self._buf = bytearray()
        self._last_tx = 0.0
        self._ping_at = None
        self._lock = threading.RLock()

    def descriptor(self):
        """The JSON object published (retained) to <topic>/meta."""
        meta = dict(self.metadata)
        meta.setdefault("schema_version", 1)
        meta["node"] = self.node
        meta["transport"] = "mqtt"
        if self.sampling_interval_s is not None:
            meta["sampling_interval_s"] = _interval(self.sampling_interval_s)
        else:
            meta.pop("sampling_interval_s", None)
        return meta

    def _drop(self):
        s, self._sock = self._sock, None
        self._buf.clear()
        self._ping_at = None
        if s is not None:
            try:
                s.close()
            except OSError:
                pass

    def _send(self, data):
        if self._sock is None:
            raise ConnectionError("not connected")
        self._sock.sendall(data)
        self._last_tx = time.monotonic()

    def _next_pid(self):
        self._pid = (self._pid % 65535) + 1
        return self._pid

    def _wait_puback(self, pid):
        ack = bytearray()
        while len(ack) < 4:
            chunk = self._sock.recv(4 - len(ack))
            if not chunk:
                raise ConnectionError("broker closed the connection while waiting for PUBACK")
            ack.extend(chunk)
        if ack[0] != 0x40 or ack[1] != 2 or struct.unpack("!H", ack[2:4])[0] != pid:
            raise ConnectionError("invalid MQTT PUBACK: %r" % (bytes(ack),))

    def _publish_raw(self, topic, payload, retain=False, qos=0):
        if qos == 1:
            pid = self._next_pid()
            hdr = 0x32 | (1 if retain else 0)
            self._send(_packet(hdr, _string(topic) + struct.pack("!H", pid) + payload))
            self._wait_puback(pid)
            return pid
        self._send(_packet(0x31 if retain else 0x30, _string(topic) + payload))
        return None

    def _build_connect_packet(self):
        flags = 0x02  # clean session
        payload = _string(self.client_id)
        if self.lwt:
            flags |= 0x24  # Will Flag (0x04) + Will Retain (0x20), QoS 0
            payload += _string(self.topic + "/availability") + _bytes(b"offline")
        if self.username is not None:
            flags |= 0x80
            payload += _string(self.username)
            if self.password is not None:
                flags |= 0x40
                pw = self.password.encode("utf-8") if isinstance(self.password, str) else bytes(self.password)
                payload += _bytes(pw)
        body = _string("MQTT") + bytes([4, flags]) + struct.pack("!H", self.keepalive) + payload
        return _packet(0x10, body)

    def begin(self):
        """Connect (or reconnect) and publish the retained descriptor. Raises OSError on failure."""
        with self._lock:
            meta = _json(self.descriptor())
            pkt = self._build_connect_packet()
            self.close()
            try:
                self._sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
                self._send(pkt)
                ack = bytearray()
                while len(ack) < 4:
                    chunk = self._sock.recv(4 - len(ack))
                    if not chunk:
                        raise ConnectionError("broker closed the connection during MQTT handshake")
                    ack.extend(chunk)
                if ack[0] != 0x20 or ack[1] != 2:
                    raise ConnectionError("invalid MQTT CONNACK: %r" % (bytes(ack),))
                if ack[3] != 0:
                    raise ConnectionError("broker refused MQTT connection (code %d)" % ack[3])
                self._publish_raw(self.topic + "/meta", meta, retain=True, qos=self.meta_qos)
                if self.lwt:
                    self._publish_raw(self.topic + "/availability", b"online", retain=True, qos=self.meta_qos)
            except BaseException:
                self._drop()
                raise

    def _alive(self):
        """Consume ping responses and detect a closed or silent connection."""
        if self._sock is None:
            return False
        try:
            while select.select([self._sock], [], [], 0)[0]:
                chunk = self._sock.recv(256)
                if not chunk:
                    self._drop()
                    return False
                self._buf.extend(chunk)
            while len(self._buf) >= 2:
                if self._buf[:2] != b"\xd0\x00":
                    self._drop()
                    return False
                del self._buf[:2]
                self._ping_at = None
            if self.keepalive:
                now = time.monotonic()
                if self._ping_at is not None:
                    if now - self._ping_at >= max(self.timeout, self.keepalive / 2.0):
                        self._drop()
                        return False
                elif now - self._last_tx >= self.keepalive * 1.5:
                    self._drop()
                    return False
                elif now - self._last_tx >= self.keepalive / 2.0:
                    self._send(b"\xc0\x00")
                    self._ping_at = now
            return True
        except (OSError, ValueError):
            self._drop()
            return False

    def loop(self):
        """Maintain keepalive between manual publishes. Returns True if still connected.

        Call this periodically from a long-running program if its publish interval is longer than
        the keepalive. It does not reconnect; the next publish() does.
        """
        with self._lock:
            return self._alive()

    def publish(self, readings):
        """Publish a flat dict of readings (QoS 0, not retained). Reconnects once if needed."""
        if not isinstance(readings, dict):
            raise TypeError("readings must be a dict")
        payload = _json(readings)
        with self._lock:
            if not self._alive():
                self.begin()
            try:
                self._publish_raw(self.topic, payload, retain=False)
            except OSError:
                self._drop()
                self.begin()
                try:
                    self._publish_raw(self.topic, payload, retain=False)
                except OSError:
                    self._drop()
                    raise

    def run_every(self, interval_s, read_fn):
        """Publish read_fn() immediately and then every interval_s seconds until Ctrl+C.

        Return None from read_fn to skip a sample. Network failures are retried with backoff.
        The connection is closed when the loop exits.
        """
        interval = _interval(interval_s)
        if self.sampling_interval_s is None:
            self.sampling_interval_s = interval
        elif self.sampling_interval_s != interval:
            log.warning("run_every uses %s s, but the descriptor reports %s s", interval, self.sampling_interval_s)

        def wait(seconds):
            end = time.monotonic() + seconds
            while True:
                left = end - time.monotonic()
                if left <= 0:
                    return
                self.loop()
                time.sleep(min(left, 1.0))

        backoff = 2
        started = False
        try:
            while True:
                if not started:
                    try:
                        self.begin()
                        started = True
                    except OSError as e:
                        log.warning("broker connection failed: %s; retry in %d s", e, backoff)
                        time.sleep(backoff)
                        backoff = min(backoff * 2, 60)
                        continue
                tick = time.monotonic()
                sample = read_fn()
                if sample is not None:
                    try:
                        self.publish(sample)
                        backoff = 2
                    except OSError as e:
                        log.warning("publish failed: %s; retry in %d s", e, backoff)
                        wait(backoff)
                        backoff = min(backoff * 2, 60)
                        continue
                wait(max(0.0, interval - (time.monotonic() - tick)))
        except KeyboardInterrupt:
            pass
        finally:
            self.close()

    def close(self):
        """Send MQTT DISCONNECT and close the socket. Safe to call more than once."""
        with self._lock:
            if self._sock is not None:
                try:
                    self._sock.sendall(b"\xe0\x00")
                except OSError:
                    pass
            self._drop()

    def __enter__(self):
        self.begin()
        return self

    def __exit__(self, *exc):
        self.close()
