"""Minimal stdlib-only systemd sd_notify helper (READY=1, WATCHDOG=1, STOPPING=1).

Zero external dependencies: talks directly to the AF_UNIX SOCK_DGRAM socket
named in NOTIFY_SOCKET. When NOTIFY_SOCKET is unset (e.g. local dev or tests),
every function is a clean no-op.
"""
import os
import socket
import threading


def notify(state):
    """Send a systemd sd_notify payload (e.g. 'READY=1', 'WATCHDOG=1').
    Returns True if sent, False if NOTIFY_SOCKET is unset or send failed."""
    addr = os.environ.get("NOTIFY_SOCKET")
    if not addr or not state:
        return False
    if addr.startswith("@"):
        addr = "\0" + addr[1:]
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
            sock.settimeout(1.0)
            sock.sendto(state.encode("utf-8"), addr)
        return True
    except OSError:
        return False


def watchdog_interval_s():
    """Return half the systemd WATCHDOG_USEC interval in seconds, or None if disabled."""
    if not os.environ.get("NOTIFY_SOCKET"):
        return None
    raw_pid = os.environ.get("WATCHDOG_PID")
    if raw_pid:
        try:
            if int(raw_pid) != os.getpid():
                return None
        except ValueError:
            return None
    raw_usec = os.environ.get("WATCHDOG_USEC")
    if not raw_usec:
        return None
    try:
        usec = int(raw_usec)
    except ValueError:
        return None
    if usec <= 0:
        return None
    return max(0.5, (usec / 1_000_000.0) / 2.0)


def start_watchdog(stop_event=None):
    """Start a daemon thread pinging WATCHDOG=1 when systemd watchdog is enabled.
    Returns (thread, stop_event) or (None, stop_event) if watchdog is inactive."""
    ev = stop_event if stop_event is not None else threading.Event()
    interval = watchdog_interval_s()
    if interval is None:
        return None, ev

    def _loop():
        while not ev.wait(interval):
            notify("WATCHDOG=1")

    t = threading.Thread(target=_loop, name="sd-watchdog", daemon=True)
    t.start()
    return t, ev
