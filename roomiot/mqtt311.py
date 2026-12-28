"""Tiny MQTT 3.1.1 client (standard library only): connect (with optional auth & LWT),
publish (QoS 0/1), subscribe (QoS 0/1), and automatic PUBACK on incoming QoS 1 packets.

Used by the RoomIoT MQTT subscriber (roomiot/mqttsub.py) and by the reference publisher in
examples/mqtt_publisher/.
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


def _bytes(b):
    b = bytes(b)
    if len(b) > 65535:
        raise MqttError("field too long")
    return struct.pack("!H", len(b)) + b


def _str(s):
    b = s.encode("utf-8") if isinstance(s, str) else bytes(s)
    return _bytes(b)


class Client:
    def __init__(self, client_id="", keepalive=60, username=None, password=None,
                 will_topic=None, will_payload=None, will_retain=False, will_qos=0):
        if password is not None and username is None:
            raise ValueError("a password requires a username in MQTT 3.1.1")
        if will_qos not in (0, 1):
            raise ValueError("will_qos must be 0 or 1")
        self.client_id = client_id
        self.keepalive = keepalive
        self.username = username
        self.password = password
        self.will_topic = will_topic
        self.will_payload = will_payload
        self.will_retain = bool(will_retain)
        self.will_qos = int(will_qos)
        self.sock = None
        self.buf = b""

    def build_connect_packet(self):
        """Build an MQTT 3.1.1 CONNECT packet with optional LWT and username/password."""
        flags = 0x02  # clean session
        payload = _str(self.client_id)
        if self.will_topic:
            flags |= 0x04 | ((self.will_qos & 3) << 3) | (0x20 if self.will_retain else 0)
            wp = self.will_payload if self.will_payload is not None else b""
            if isinstance(wp, str):
                wp = wp.encode("utf-8")
            payload += _str(self.will_topic) + _bytes(wp)
        if self.username is not None:
            flags |= 0x80
            payload += _str(self.username)
            if self.password is not None:
                flags |= 0x40
                pw = self.password.encode("utf-8") if isinstance(self.password, str) else bytes(self.password)
                payload += _bytes(pw)
        vh = _str("MQTT") + bytes([4, flags, self.keepalive >> 8, self.keepalive & 0xFF])
        body = vh + payload
        return bytes([0x10]) + _rl(len(body)) + body

    def connect(self, host, port=1883, timeout=10):
        self.close()
        s = socket.create_connection((host, int(port)), timeout=timeout)
        s.settimeout(timeout)
        self.sock, self.buf = s, b""
        s.sendall(self.build_connect_packet())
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

    def _next_pid(self):
        self._pid = (getattr(self, "_pid", 0) % 65535) + 1
        return self._pid

    def puback(self, pid):
        """Send MQTT 3.1.1 PUBACK for a received QoS 1 PUBLISH."""
        self.sock.sendall(bytes([0x40, 0x02]) + struct.pack("!H", int(pid) & 0xFFFF))

    def publish(self, topic, payload, retain=False, qos=0, wait_ack=True):
        if qos not in (0, 1):
            raise ValueError("qos must be 0 or 1")
        if isinstance(payload, str):
            payload = payload.encode("utf-8")
        if qos == 0:
            body = _str(topic) + payload
            self.sock.sendall(bytes([0x30 | (1 if retain else 0)]) + _rl(len(body)) + body)
            return None
        pid = self._next_pid()
        body = _str(topic) + struct.pack("!H", pid) + payload
        self.sock.sendall(bytes([0x32 | (1 if retain else 0)]) + _rl(len(body)) + body)
        if wait_ack:
            for _ in range(16):
                ptype, _flags, pbody = self._read_packet()
                if ptype == 4 and len(pbody) >= 2 and struct.unpack("!H", pbody[:2])[0] == pid:
                    return pid
            raise MqttError("did not receive PUBACK for packet %d" % pid)
        return pid

    def subscribe(self, topics, qos=0):
        topics = list(topics)
        if not topics:
            return
        q = 1 if qos else 0
        pid = self._next_pid()
        body = struct.pack("!H", pid) + b"".join(_str(t) + bytes([q]) for t in topics)
        self.sock.sendall(bytes([0x82]) + _rl(len(body)) + body)

    def unsubscribe(self, topics):
        topics = list(topics)
        if not topics:
            return
        pid = self._next_pid()
        body = struct.pack("!H", pid) + b"".join(_str(t) for t in topics)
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
            qos = (flags >> 1) & 3
            if qos > 0:
                if len(rest) < 2:
                    raise MqttError("malformed PUBLISH packet id")
                pid = struct.unpack("!H", rest[:2])[0]
                rest = rest[2:]
                if qos == 1:
                    self.puback(pid)
            return ("publish", topic, rest, bool(flags & 1))
        return ({2: "connack", 4: "puback", 9: "suback", 11: "unsuback", 13: "pingresp"}.get(ptype, "other"), body)
