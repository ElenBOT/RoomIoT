"""Tiny MQTT 3.1.1 client (standard library only): connect, publish, subscribe, QoS 0.

Used by the RoomIoT MQTT subscriber (roomiot/mqttsub.py) and by the reference publisher in
examples/mqtt_publisher/. QoS 0 is enough for periodic sensor telemetry: a lost sample is
followed by the next one, and the offline timeout detects a node that stopped publishing.
"""
import socket
import struct


class MqttError(Exception):
    pass


def _rl(n):
    out = bytearray()
    while True:
        b = n % 128
        n //= 128
        if n:
            b |= 0x80
        out.append(b)
        if not n:
            return bytes(out)


def _str(s):
    b = s.encode("utf-8") if isinstance(s, str) else s
    return struct.pack("!H", len(b)) + b


class Client:
    def __init__(self, client_id="", keepalive=60):
        self.client_id = client_id
        self.keepalive = keepalive
        self.sock = None
        self.buf = b""

    def connect(self, host, port=1883, timeout=10):
        self.close()
        s = socket.create_connection((host, int(port)), timeout=timeout)
        s.settimeout(timeout)
        self.sock, self.buf = s, b""
        vh = _str("MQTT") + bytes([4, 0x02, self.keepalive >> 8, self.keepalive & 0xFF])   # clean session
        body = vh + _str(self.client_id)
        s.sendall(bytes([0x10]) + _rl(len(body)) + body)
        ptype, _flags, payload = self._read_packet()
        if ptype != 2 or len(payload) < 2 or payload[1] != 0:
            code = payload[1] if len(payload) > 1 else "?"
            self.close()
            raise MqttError("broker refused the connection (CONNACK %s)" % code)
        return True

    def close(self):
        if self.sock is not None:
            try:
                self.sock.close()
            except OSError:
                pass
        self.sock = None

    def publish(self, topic, payload, retain=False):
        if isinstance(payload, str):
            payload = payload.encode("utf-8")
        body = _str(topic) + payload
        self.sock.sendall(bytes([0x30 | (1 if retain else 0)]) + _rl(len(body)) + body)

    def subscribe(self, topics):
        topics = list(topics)
        if not topics:
            return
        self._pid = (getattr(self, "_pid", 0) % 65535) + 1
        body = struct.pack("!H", self._pid) + b"".join(_str(t) + bytes([0]) for t in topics)
        self.sock.sendall(bytes([0x82]) + _rl(len(body)) + body)

    def unsubscribe(self, topics):
        topics = list(topics)
        if not topics:
            return
        self._pid = (getattr(self, "_pid", 0) % 65535) + 1
        body = struct.pack("!H", self._pid) + b"".join(_str(t) for t in topics)
        self.sock.sendall(bytes([0xA2]) + _rl(len(body)) + body)

    def ping(self):
        self.sock.sendall(b"\xc0\x00")

    def _recv_more(self):
        chunk = self.sock.recv(65536)
        if not chunk:
            raise MqttError("broker closed the connection")
        self.buf += chunk

    def _read_packet(self):
        while len(self.buf) < 2:
            self._recv_more()
        # remaining length
        while True:
            mult, n, i = 1, 0, 1
            while True:
                if i >= len(self.buf):
                    self._recv_more()
                    continue
                b = self.buf[i]
                n += (b & 0x7F) * mult
                mult *= 128
                i += 1
                if not b & 0x80:
                    break
                if mult > 128 ** 3:
                    raise MqttError("malformed remaining length")
            if len(self.buf) >= i + n:
                break
            self._recv_more()
        head = self.buf[0]
        body = self.buf[i:i + n]
        self.buf = self.buf[i + n:]
        return head >> 4, head & 0x0F, body

    def read(self, timeout):
        """Next packet: ("publish", topic, payload_bytes, retain) or (kind, ...). None on timeout."""
        if self.sock is None:
            raise MqttError("not connected")
        if not self.buf:
            self.sock.settimeout(timeout)
            try:
                self._recv_more()
            except socket.timeout:
                return None
        ptype, flags, body = self._read_packet()
        if ptype == 3:
            if len(body) < 2:
                raise MqttError("malformed PUBLISH")
            tl = struct.unpack("!H", body[:2])[0]
            topic = body[2:2 + tl].decode("utf-8", "replace")
            rest = body[2 + tl:]
            if (flags >> 1) & 3:
                rest = rest[2:]          # QoS > 0 carries a packet id
            return ("publish", topic, rest, bool(flags & 1))
        return ({2: "connack", 9: "suback", 11: "unsuback", 13: "pingresp"}.get(ptype, "other"), body)
