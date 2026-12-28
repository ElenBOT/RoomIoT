"""Lightweight thread-safe Server-Sent Events (SSE) pub/sub bus.

Bounded per-client queues with drop-oldest backpressure guarantee that a slow or
stalled browser tab can never block sensorpipe or leak memory.
"""
import json
import queue
import threading

KEEPALIVE_S = 25.0


class EventBus:
    def __init__(self, max_clients=32, max_queue=64):
        self.max_clients = int(max_clients)
        self.max_queue = int(max_queue)
        self._lock = threading.Lock()
        self._next_id = 1
        self._clients = {}

    def subscribe(self):
        """Register a new SSE client. Returns (client_id, Queue) or None if at capacity."""
        with self._lock:
            if len(self._clients) >= self.max_clients:
                return None
            cid = self._next_id
            self._next_id += 1
            q = queue.Queue(maxsize=self.max_queue)
            self._clients[cid] = q
            return cid, q

    def unsubscribe(self, cid):
        with self._lock:
            self._clients.pop(cid, None)

    def client_count(self):
        with self._lock:
            return len(self._clients)

    def publish(self, event_type, data):
        """Publish an SSE event to all active clients (non-blocking, drop-oldest on full)."""
        payload = json.dumps(data, separators=(",", ":"), ensure_ascii=False)
        frame = ("event: %s\ndata: %s\n\n" % (event_type, payload)).encode("utf-8")
        with self._lock:
            queues = list(self._clients.values())
        delivered = 0
        for q in queues:
            try:
                q.put_nowait(frame)
                delivered += 1
            except queue.Full:
                try:
                    q.get_nowait()
                except queue.Empty:
                    pass
                try:
                    q.put_nowait(frame)
                    delivered += 1
                except queue.Full:
                    pass
        return delivered

    def close_all(self):
        """Signal all active SSE handlers to exit cleanly (used on server shutdown)."""
        with self._lock:
            queues = list(self._clients.values())
            self._clients.clear()
        for q in queues:
            try:
                q.put_nowait(None)
            except queue.Full:
                try:
                    q.get_nowait()
                except queue.Empty:
                    pass
                try:
                    q.put_nowait(None)
                except queue.Full:
                    pass


BUS = EventBus()
