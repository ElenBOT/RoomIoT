"""Test isolation guard (GB-76).

Importing this module, which every test file does first, keeps the test process and any
server it starts away from the live installation:
  * data/sensor_prefs.json, data/pages.json, data/sensord, data/detectors, data/alerts.json,
    data/ctl.db and data/controller_prefs.json are redirected to a private temporary copy;
  * the sensor pool directory is a temporary directory, never /run/sensor_ctx or /dev/shm;
  * HTTP requests to 127.0.0.1:8080 / localhost:8080 (the live service port) are sent to a
    private Room IoT server started from a temporary copy of the checkout, on a free port.
Legacy tests keep their literal "http://127.0.0.1:8080" and jsdom snippets read
ROOMIOT_TEST_BASE; neither can reach the live service.
"""
import atexit
import http.client
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIVE_PORTS = {8080}
_LOOPBACK = {"127.0.0.1", "localhost", "::1", "0.0.0.0"}

if os.environ.get("ROOMIOT_TEST_GUARD") != "active":
    TMP = tempfile.mkdtemp(prefix="roomiot-test-")
    DATA = os.path.join(TMP, "data")
    os.makedirs(os.path.join(DATA, "sensord"), exist_ok=True)
    live_data = os.path.join(ROOT, "data")
    if os.path.isdir(live_data):
        # Read-only snapshot of the checkout's data so tests see the same dashboards/prefs,
        # without the large history database (tests build their own).
        for name in os.listdir(live_data):
            src = os.path.join(live_data, name)
            dst = os.path.join(DATA, name)
            if name == "sensord":
                for sub in os.listdir(src):
                    if sub.startswith("history.db"):
                        continue
                    s2 = os.path.join(src, sub)
                    d2 = os.path.join(dst, sub)
                    if os.path.isdir(s2):
                        shutil.copytree(s2, d2, symlinks=True)
                    else:
                        shutil.copy2(s2, d2)
            elif os.path.isdir(src):
                shutil.copytree(src, dst, symlinks=True)
            elif not name.endswith((".db", ".db-wal", ".db-shm")):
                shutil.copy2(src, dst)
    CTX = os.path.join(TMP, "sensor_ctx")
    os.makedirs(CTX, exist_ok=True)

    os.environ["ROOMIOT_TEST_GUARD"] = "active"
    os.environ["ROOMIOT_TEST_TMP"] = TMP
    os.environ["ROOMIOT_PREFS"] = os.path.join(DATA, "sensor_prefs.json")
    os.environ["SENSORD_DATA"] = os.path.join(DATA, "sensord")
    os.environ["SENSOR_CTX_DIR"] = CTX
    os.environ["CTL_DATA"] = DATA
    os.environ["ROOMIOT_ALERTS"] = os.path.join(DATA, "alerts.json")
    os.environ["ROOMIOT_TEST_PAGES"] = os.path.join(DATA, "pages.json")
    os.environ["ROOMIOT_TEST_DATA"] = DATA
    os.environ.setdefault("CTL_NOSCHED", "1")

    _live_roots = [os.path.realpath(live_data), "/run/sensor_ctx", "/dev/shm/sensor_ctx"]

    def _is_live(path):
        try:
            rp = os.path.realpath(os.fspath(path))
        except TypeError:
            return False
        return any(rp == r or rp.startswith(r + os.sep) for r in _live_roots)

    # Refuse writes to live locations even if some code path still points there.
    _WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC

    def _audit(event, args):
        if event == "open":
            path, mode, flags = (list(args) + [None, None, 0])[:3]
            writing = (isinstance(mode, str) and any(c in mode for c in "wax+")) or \
                      (isinstance(flags, int) and flags & _WRITE_FLAGS)
            if writing and path is not None and not isinstance(path, int) and _is_live(path):
                raise PermissionError("test isolation: refusing to write live path %r" % (path,))
        elif event in ("os.remove", "os.rmdir", "os.mkdir", "os.rename", "os.truncate", "shutil.rmtree"):
            for p in args[:2]:
                if isinstance(p, (str, bytes, os.PathLike)) and _is_live(p):
                    raise PermissionError("test isolation: refusing %s on live path %r" % (event, p))

    sys.addaudithook(_audit)

    def _patch_paths():
        """Point module constants that were computed from the project root at the temp copy."""
        data = DATA
        mapping = {
            "page_schema": {"DATA_FILE": os.path.join(data, "pages.json"),
                            "HISTORY_DB": os.path.join(data, "sensord", "history.db")},
            "detectors": {"DATA_DIR": os.path.join(data, "detectors")},
            "controllers": {"PREFS": os.path.join(data, "controller_prefs.json")},
        }
        for modname, attrs in mapping.items():
            mod = sys.modules.get(modname)
            if mod is None:
                continue
            for attr, val in attrs.items():
                if hasattr(mod, attr):
                    setattr(mod, attr, val)
        pm = sys.modules.get("pages")
        if pm is not None:
            pm.PAGES_PATH = os.path.join(data, "pages.json")   # rollups reads pages through this
        for modname in ("pages", "page_query"):
            mod = sys.modules.get(modname)
            if mod is None:
                continue
            for attr, val in (("DATA_FILE", os.path.join(data, "pages.json")),
                              ("HISTORY_DB", os.path.join(data, "sensord", "history.db"))):
                if hasattr(mod, attr):
                    setattr(mod, attr, val)

    # Modules imported after this guard still compute pages/detectors paths from the project
    # root, so patch each of them right after it is executed.
    import importlib.abc

    mapping_names = ("page_schema", "pages", "page_query", "detectors", "controllers")

    class _PatchLoader(importlib.abc.Loader):
        def __init__(self, inner):
            self.inner = inner

        def create_module(self, spec):
            return self.inner.create_module(spec)

        def exec_module(self, module):
            self.inner.exec_module(module)
            _patch_paths()

    class _PatchFinder(importlib.abc.MetaPathFinder):
        def find_spec(self, fullname, path, target=None):
            if fullname not in mapping_names:
                return None
            spec = None
            for f in sys.meta_path:
                if f is self:
                    continue
                spec = f.find_spec(fullname, path, target)
                if spec is not None:
                    break
            if spec is None or spec.loader is None or isinstance(spec.loader, _PatchLoader):
                return None
            spec.loader = _PatchLoader(spec.loader)
            return spec

    sys.meta_path.insert(0, _PatchFinder())
    _patch_paths()

    _server = {"proc": None, "port": None, "dir": None}

    def _free_port():
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        return port

    def _start_server():
        if _server["proc"] is not None:
            return _server["port"]
        sd = tempfile.mkdtemp(prefix="roomiot-test-server-")
        _server["dir"] = sd
        ignore = shutil.ignore_patterns(".git", "__pycache__", "history.db*", "node_modules")
        for name in os.listdir(ROOT):
            if name in (".git", "__pycache__", "node_modules"):
                continue
            src = os.path.join(ROOT, name)
            dst = os.path.join(sd, name)
            if os.path.isdir(src):
                shutil.copytree(src, dst, ignore=ignore, symlinks=True)
            else:
                shutil.copy2(src, dst)
        # the private server sees the same data snapshot as this test process
        shutil.rmtree(os.path.join(sd, "data"), ignore_errors=True)
        shutil.copytree(DATA, os.path.join(sd, "data"), symlinks=True)
        port = _free_port()
        env = dict(os.environ)
        env.pop("ROOMIOT_TEST_GUARD", None)
        for k in ("ROOMIOT_PREFS", "SENSORD_DATA", "SENSOR_CTX_DIR", "CTL_DATA", "ROOMIOT_ALERTS"):
            env.pop(k, None)
        env.update({
            "DEV_PORT": str(port),
            "CTL_NOSCHED": "1",
            "SENSORD_AUTOSTART": "0",
            "SENSOR_CTX_DIR": os.path.join(sd, "ctx"),
            "ROOMIOT_MQTT_PORT": "1",          # never talk to the live broker from tests
            "DEV_UPSTREAM": "http://127.0.0.1:%d" % port,
        })
        log = open(os.path.join(sd, "server.log"), "w")
        proc = subprocess.Popen([sys.executable, os.path.join(sd, "roomiot", "server.py")], cwd=sd, env=env,
                                stdout=log, stderr=subprocess.STDOUT)
        _server.update(proc=proc, port=port)
        deadline = time.time() + 30
        while time.time() < deadline:
            if proc.poll() is not None:
                break
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                    break
            except OSError:
                time.sleep(0.1)
        os.environ["ROOMIOT_TEST_BASE"] = "http://127.0.0.1:%d" % port
        os.environ["ROOMIOT_TEST_SERVER_DIR"] = sd
        return port

    def _stop_server():
        p = _server["proc"]
        if p is not None and p.poll() is None:
            p.terminate()
            try:
                p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                p.kill()
        for d in (_server["dir"], TMP):
            if d:
                shutil.rmtree(d, ignore_errors=True)

    atexit.register(_stop_server)

    def _live_target(host, port):
        return host in _LOOPBACK and port in LIVE_PORTS

    _orig_connect = http.client.HTTPConnection.connect

    def _connect(self):
        host = self.host
        port = self.port
        if _live_target(host, port):
            self.host = "127.0.0.1"
            self.port = _start_server()
        elif port in LIVE_PORTS and host in _LOOPBACK:
            raise ConnectionRefusedError("test isolation: live port blocked")
        return _orig_connect(self)

    http.client.HTTPConnection.connect = _connect
    os.environ.setdefault("ROOMIOT_TEST_BASE", "http://127.0.0.1:9")
