"""t52u: device registry (devreg), read-only status (hubinfo) and the /hub/* routes."""
import http.server
import json
import os
import shutil
import socketserver
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent / "roomiot"))
# t59u: never read or write the real sensors/ folder from a test
os.environ["HUB_SENSORS"] = tempfile.mkdtemp(prefix="t59u-hub-sensors-")
os.environ.setdefault("ROOMIOT_PREFS", os.path.join(tempfile.mkdtemp(prefix="t92u-prefs-"), "sensor_prefs.json"))  # t92u: never touch data/sensor_prefs.json
import sensordefs  # noqa: E402
import devreg  # noqa: E402
import hubinfo  # noqa: E402


def dev(**kw):
    d = {"id": "x2", "type": "temp_hum", "name": "2F temp", "page": "index.html?dev=x2",
         "nav": {"visible": True, "order": 9}, "source": {"kind": "simulated"}}
    d.update(kw)
    return d


class Registry(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.old = devreg.PATH
        devreg.PATH = os.path.join(self.tmp, "devices.json")

    def tearDown(self):
        devreg.PATH = self.old
        shutil.rmtree(self.tmp)

    def test_defaults_seed_the_current_setup(self):
        r = devreg.validate(devreg.defaults())
        ids = [(d["id"], d["type"], d["source"]["kind"], d["page"], d["nav"]["visible"]) for d in r["devices"]]
        self.assertEqual(ids, [("temp", "temp_hum", "real", "index.html", True),
                               ("ac", "ir_ac", "not_wired", "ir-ac.html", True),
                               ("light", "light", "simulated", "light.html", True),
                               ("air", "air", "simulated", "air.html", True),
                               ("rf433", "rf433", "planned", None, False)])
        self.assertEqual([d["nav"]["order"] for d in r["devices"]], [1, 2, 3, 4, 5])

    def test_missing_file_means_defaults(self):
        doc, warn = devreg.load()
        self.assertIsNone(warn)
        self.assertEqual(len(doc["devices"]), 5)

    def test_corrupt_file_falls_back_with_warning(self):
        Path(devreg.PATH).write_text("{nope")
        doc, warn = devreg.load()
        self.assertEqual(len(doc["devices"]), 5)
        self.assertIn("unreadable", warn)

    def test_multiple_instances_and_order(self):
        d = devreg.defaults()
        d["devices"].append(dev())
        d["devices"].append(dev(id="ac2", type="ir_ac", name="1F AC", page="ir-ac.html?dev=ac2",
                                source={"kind": "not_wired"}, nav={"visible": True, "order": 0}))
        r = devreg.validate(d)
        self.assertEqual(r["devices"][0]["id"], "ac2")      # order 0 sorts first, then renumbered
        self.assertEqual([x["nav"]["order"] for x in r["devices"]], list(range(1, 8)))
        x2 = next(x for x in r["devices"] if x["id"] == "x2")
        self.assertFalse(x2["builtin"])
        self.assertEqual(x2["icon"], "🌡️")                 # default icon from the type

    def test_rejects_bad_input(self):
        bad = [
            ({"devices": "x"}, "expected"),
            ({"devices": [dev(id="Bad Id")]}, "id must be"),
            ({"devices": [dev(), dev()]}, "duplicate"),
            ({"devices": [dev(type="toaster")]}, "unknown type"),
            ({"devices": [dev(page="light.html?dev=x2")]}, "uses index.html"),
            ({"devices": [dev(page="javascript:alert(1)")]}, "page must be"),
            ({"devices": [dev(page="../../etc/passwd")]}, "page must be"),
            ({"devices": [dev(type="rf433", page="index.html")]}, "no page yet"),
            ({"devices": [dev(source={"kind": "magic"})]}, "source.kind"),
            ({"devices": [dev(type="light", page="light.html?dev=x2", source={"kind": "real"})]}, "only temp_hum"),
            ({"devices": [dev(name="x" * 41)]}, "longer than"),
            ({"devices": [dev(name="a\nb")]}, "control"),
            ({"devices": [dev(nav={"order": "first"})]}, "nav.order"),
            ({"devices": [dev(id="d%d" % i) for i in range(40)]}, "at most"),
        ]
        for doc, msg in bad:
            with self.assertRaises(devreg.RegistryError, msg=msg) as cm:
                devreg.validate(doc)
            self.assertIn(msg, str(cm.exception))

    def test_builtins_keep_what_they_are_but_can_be_renamed_hidden_moved(self):
        d = devreg.defaults()
        t = d["devices"][0]
        t.update(name="客廳", source={"kind": "simulated"}, page=None, type="light")
        t["nav"] = {"visible": False, "order": 99}
        r = devreg.validate(d)
        t2 = next(x for x in r["devices"] if x["id"] == "temp")
        self.assertEqual((t2["type"], t2["page"], t2["source"]["kind"]), ("temp_hum", "index.html", "real"))
        self.assertEqual(t2["name"], "客廳")
        self.assertFalse(t2["nav"]["visible"])
        self.assertEqual(r["devices"][-1]["id"], "temp")

    def test_builtins_cannot_disappear(self):
        r = devreg.validate({"devices": [dev()]})
        self.assertEqual(sorted(x["id"] for x in r["devices"]), ["ac", "air", "light", "rf433", "temp", "x2"])
        self.assertEqual(r["devices"][0]["id"], "x2")

    def test_no_page_never_visible(self):
        d = devreg.defaults()
        d["devices"][4]["nav"]["visible"] = True        # rf433
        d["devices"].append(dev(id="rf2", type="rf433", page=None, source={"kind": "planned"}))
        r = devreg.validate(d)
        self.assertFalse(next(x for x in r["devices"] if x["id"] == "rf433")["nav"]["visible"])
        self.assertFalse(next(x for x in r["devices"] if x["id"] == "rf2")["nav"]["visible"])

    def test_save_is_atomic_and_keeps_previous(self):
        d = devreg.defaults()
        devreg.save(d)
        d["devices"][0]["name"] = "1F temp"
        devreg.save(d)
        self.assertEqual(json.loads(Path(devreg.PATH).read_text())["devices"][0]["name"], "1F temp")
        self.assertEqual(json.loads(Path(devreg.PATH + ".bak").read_text())["devices"][0]["name"], "")
        self.assertFalse(os.path.exists(devreg.PATH + ".tmp"))
        with self.assertRaises(devreg.RegistryError):
            devreg.save({"devices": [dev(type="x")]})
        self.assertEqual(json.loads(Path(devreg.PATH).read_text())["devices"][0]["name"], "1F temp")

    def test_js_default_matches_python_default(self):
        if not shutil.which("node"):
            self.skipTest("node not installed")
        import subprocess
        js = subprocess.run(["node", "-e", "require(%r);console.log(JSON.stringify(globalThis.RoomNav.DEFAULT))"
                             % str(HERE.parent / "static" / "nav.js")], capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(js.stdout), devreg.DEFAULT)


def page(**kw):
    d = {"id": "bed", "type": "custom", "name": "Bedroom", "page": "page.html?id=bed",
         "nav": {"visible": True, "order": 9}, "source": {"kind": "planned"},
         "layout": {"values": ["temp", "lux"], "tiles": ["temp", "lux"],
                    "charts": [{"title": "T", "series": [{"value": "temp", "color": "#E0663D"}]}]}}
    d.update(kw)
    return d


class CustomPages(unittest.TestCase):
    """t53u: user pages made with Add page, the truthful sensor label and dev settings."""
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.old = (devreg.PATH, devreg.SETTINGS_PATH)
        devreg.PATH = os.path.join(self.tmp, "devices.json")
        devreg.SETTINGS_PATH = os.path.join(self.tmp, "dev_settings.json")
        self.old_sd = sensordefs.DIR
        sensordefs.DIR = os.path.join(self.tmp, "sensors")

    def tearDown(self):
        devreg.PATH, devreg.SETTINGS_PATH = self.old
        sensordefs.DIR = self.old_sd
        shutil.rmtree(self.tmp)

    def reg_with(self, *devs):
        r = devreg.defaults()
        r["devices"].extend(devs)
        return devreg.validate(r)

    def test_truthful_model(self):
        t = devreg.validate(devreg.defaults())["devices"][0]
        self.assertEqual(t["source"]["model"], "DHT11")
        self.assertNotIn("page_label", t["source"])
        # even if a stored file says otherwise, the built-in is forced back
        r = devreg.defaults()
        r["devices"][0]["source"] = {"kind": "real", "model": "AHT21"}
        self.assertEqual(devreg.validate(r)["devices"][0]["source"]["model"], "DHT11")

    def test_custom_page_valid_and_normalised(self):
        d = [x for x in self.reg_with(page())["devices"] if x["id"] == "bed"][0]
        self.assertEqual(d["source"], {"kind": "real", "model": ""})    # derived: temp is measured
        self.assertEqual(d["layout"]["charts"][0]["series"][0]["color"], "#e0663d")
        self.assertFalse(d["builtin"])
        sim = page(layout={"values": ["lux", "eco2"], "tiles": [], "charts": [{"title": "", "series": [{"value": "lux", "color": "#123456"}]}]})
        self.assertEqual([x for x in self.reg_with(sim)["devices"] if x["id"] == "bed"][0]["source"]["kind"], "simulated")

    def test_custom_page_rejects(self):
        bad = [
            page(page="page.html?id=other"),
            page(page="index.html?dev=bed"),
            page(layout=None),
            page(layout={"values": [], "tiles": [], "charts": []}),
            page(layout={"values": ["temp", "co"], "tiles": [], "charts": []}),
            page(layout={"values": ["temp"], "tiles": ["lux"], "charts": []}),
            page(layout={"values": ["temp"], "tiles": [], "charts": []}),
            page(layout={"values": ["temp"], "tiles": ["temp"] * 9, "charts": []}),
            page(layout={"values": ["temp"], "tiles": [], "charts": [{"series": []}]}),
            page(layout={"values": ["temp"], "tiles": [], "charts": [{"series": [{"value": "temp", "color": "red"}]}]}),
            page(layout={"values": ["temp"], "tiles": [], "charts": [{"series": [{"value": "temp", "color": "#000000"}, {"value": "temp", "color": "#111111"}]}]}),
            page(layout={"values": ["temp", "hum", "lux", "eco2", "tvoc"], "tiles": [], "charts": [{"series": [{"value": v, "color": "#000000"} for v in ("temp", "hum", "lux", "eco2", "tvoc")]}]}),
            page(layout={"values": ["temp"], "tiles": ["temp"], "charts": [{"series": [{"value": "temp", "color": "#000000"}]}] * 7}),
            dev(page="page.html?id=x2"),
        ]
        for b in bad:
            with self.assertRaises(devreg.RegistryError, msg=json.dumps(b)[:200]):
                self.reg_with(b)

    def test_delete_page_only_removes_config(self):
        devreg.save(self.reg_with(page()))
        r, _ = devreg.load()
        r["devices"] = [d for d in r["devices"] if d["id"] != "bed"]
        devreg.save(r)
        self.assertEqual([d["id"] for d in devreg.load()[0]["devices"]], ["temp", "ac", "light", "air", "rf433"])

    def test_settings(self):
        s = devreg.load_settings()
        self.assertEqual(s["sampling"]["light"]["interval_s"], 60)
        out = devreg.save_settings({"sampling": {"light": {"interval_s": 120}, "temp": {"desired_sample_s": 30}}})
        self.assertEqual(out["sampling"]["light"]["interval_s"], 120)
        self.assertEqual(out["sampling"]["air"]["interval_s"], 60)
        self.assertEqual(out["sampling"]["temp"], {"desired_sample_s": 30, "desired_store_s": None})
        self.assertEqual(devreg.load_settings(), out)
        for bad in ({}, {"sampling": {"light": {"interval_s": 5}}}, {"sampling": {"air": {"interval_s": 1.5}}},
                    {"sampling": {"light": {"interval_s": True}}}, {"sampling": {"temp": {"desired_sample_s": 1}}},
                    {"sampling": {"temp": {"desired_store_s": 100000}}}):
            with self.assertRaises(devreg.RegistryError, msg=str(bad)):
                devreg.save_settings(bad)
        # t59u: the rate is also written to the BH1750 definition, which wins over a broken file
        self.assertEqual(sensordefs.get("bh1750")["sampling"]["interval_s"], 120)
        Path(devreg.SETTINGS_PATH).write_text("{nope")
        self.assertEqual(devreg.load_settings()["sampling"]["light"]["interval_s"], 120)
        self.assertEqual(devreg.load_settings()["sampling"]["air"]["interval_s"], 60)

    def test_js_values_match_python(self):
        if not shutil.which("node"):
            self.skipTest("node not installed")
        import subprocess
        js = subprocess.run(["node", "-e", "global.localStorage={getItem(){return null},setItem(){}};require(%r);"
                             "const V=globalThis.RoomNav.VALUES;console.log(JSON.stringify(Object.fromEntries(Object.entries(V).map(([k,v])=>[k,{src:v.src,unit:v.unit}]))))"
                             % str(HERE.parent / "static" / "nav.js")], capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(js.stdout), devreg.VALUES)


class Status(unittest.TestCase):
    NOW = 1_800_000_000

    def svc(self, up=10_000, active="active"):
        return {"unit": "dht-web", "known": True, "active": active, "since": self.NOW - up}

    def cur(self, age):
        return {"reading": {"ts": self.NOW - age, "temp": 27.0, "hum": 61.0}, "error": None}

    def test_temp_status(self):
        S = hubinfo.temp_status
        self.assertEqual(S(self.svc(), self.NOW, self.cur(20))["status"], "working")
        self.assertEqual(S(self.svc(), self.NOW, self.cur(179))["status"], "working")
        x = S(self.svc(), self.NOW, self.cur(180))
        self.assertEqual((x["status"], x["reason"], x["age_s"]), ("disconnected", "stale", 180))
        x = S(self.svc(up=40), self.NOW, self.cur(900))
        self.assertEqual((x["status"], x["reason"]), ("starting", "first_reading_pending"))
        self.assertEqual(S(self.svc(up=40), self.NOW, self.cur(5))["status"], "working")
        self.assertEqual(S(self.svc(active="activating"), self.NOW, self.cur(900))["status"], "starting")
        x = S(self.svc(active="failed"), self.NOW, self.cur(5))
        self.assertEqual((x["status"], x["reason"]), ("disconnected", "service_failed"))
        x = S(self.svc(), self.NOW, None, "connection refused")
        self.assertEqual((x["status"], x["reason"]), ("disconnected", "service_unreachable"))
        x = S(self.svc(), self.NOW, {"reading": None, "error": "checksum"})
        self.assertEqual((x["status"], x["reason"], x["sensor_error"]), ("disconnected", "no_reading", "checksum"))
        self.assertEqual(S({"unit": "dht-web", "known": False}, self.NOW, self.cur(10))["status"], "working")

    def test_device_status_kinds(self):
        reg = devreg.validate(devreg.defaults())
        old = hubinfo._get
        hubinfo._get = lambda p, t=6: self.cur(30) if p == "/api/current" else {}
        try:
            st = hubinfo.device_status(reg, {"services": [self.svc()]}, {"dry_run": True}, self.NOW)
        finally:
            hubinfo._get = old
        self.assertEqual({k: v["status"] for k, v in st.items()},
                         {"temp": "working", "ac": "not_wired", "light": "simulated", "air": "simulated", "rf433": "planned"})
        self.assertEqual(st["ac"]["ac"], {"dry_run": True})

    def test_lan_ips_skip_loopback_tailscale_docker(self):
        old = hubinfo._run
        hubinfo._run = lambda a, timeout=3: ("1: lo    inet 127.0.0.1/8 scope host lo\n"
                                             "3: wlan0    inet 192.168.1.101/24 brd 192.168.1.255 scope global wlan0\n"
                                             "4: tailscale0    inet 100.64.0.11/32 scope global tailscale0\n"
                                             "5: docker0    inet 172.17.0.1/16 scope global docker0\n")
        try:
            self.assertEqual(hubinfo.lan_ips(), [{"iface": "wlan0", "ip": "192.168.1.101"}])
        finally:
            hubinfo._run = old

    def test_tailscale_only_own_names_no_secrets(self):
        sample = {"BackendState": "Running", "MagicDNSSuffix": "example.ts.net",
                  "Self": {"DNSName": "op0-node.example.ts.net.", "TailscaleIPs": ["100.64.0.11", "fd7a::1"],
                           "Online": True, "PublicKey": "nodekey:SECRET", "UserID": 123},
                  "User": {"123": {"LoginName": "someone@example.com"}},
                  "Peer": {"nodekey:abc": {"HostName": "laptop"}}}
        old = hubinfo._run
        hubinfo._run = lambda a, timeout=3: json.dumps(sample)
        try:
            t = hubinfo.tailscale()
        finally:
            hubinfo._run = old
        self.assertEqual(t, {"available": True, "state": "Running", "online": True,
                             "dns": "op0-node.example.ts.net", "ip4": "100.64.0.11", "ip6": "fd7a::1"})
        self.assertNotIn("SECRET", json.dumps(t))
        hubinfo._run = lambda a, timeout=3: None
        try:
            self.assertEqual(hubinfo.tailscale(), {"available": False})
        finally:
            hubinfo._run = old


class _Up(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        now = int(time.time())
        if self.path.startswith("/api/current"):
            o = {"reading": {"ts": now - 15, "temp": 26.5, "hum": 60.0}, "error": None}
        elif self.path.startswith("/api/stats"):
            o = {"count": 10, "first_ts": now - 86400, "db_bytes": 4096}
        elif self.path.startswith("/api/config"):
            o = {"sample_interval_s": 60, "store_interval_s": 60, "ac_params": {}}
        else:
            self.send_response(404)
            self.end_headers()
            return
        b = json.dumps(o).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)


class Routes(unittest.TestCase):
    """devserver /hub/* in-process against a fake upstream (production is never contacted)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        os.environ["HUB_DEVICES"] = os.path.join(cls.tmp, "devices.json")
        os.environ["HUB_SETTINGS"] = os.path.join(cls.tmp, "dev_settings.json")
        os.environ["CTL_DATA"] = cls.tmp
        cls.up = socketserver.TCPServer(("127.0.0.1", 0), _Up)
        threading.Thread(target=cls.up.serve_forever, daemon=True).start()
        import server as devserver
        cls.ds = devserver
        if devserver.CTL_OK:                       # never touch the live ctl.db from a test
            devserver.ctl_store.set_db_path(os.path.join(cls.tmp, "ctl.db"))
            devserver.ctl_store.init()
        cls.old = (devreg.PATH, hubinfo.UPSTREAM, devserver.UPSTREAM, devreg.SETTINGS_PATH)
        devreg.PATH = os.environ["HUB_DEVICES"]
        devreg.SETTINGS_PATH = os.environ["HUB_SETTINGS"]
        hubinfo.UPSTREAM = "http://127.0.0.1:%d" % cls.up.server_address[1]
        hubinfo._cache.update(t=0, sys=None)
        devserver.UPSTREAM = hubinfo.UPSTREAM

        class S4(socketserver.ThreadingMixIn, http.server.HTTPServer):
            daemon_threads = True
        cls.srv = S4(("127.0.0.1", 0), devserver.H)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = "http://127.0.0.1:%d" % cls.srv.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.up.shutdown()
        if cls.ds.CTL_OK:
            cls.ds.ctl_store.close()
        devreg.PATH, hubinfo.UPSTREAM, cls.ds.UPSTREAM, devreg.SETTINGS_PATH = cls.old
        hubinfo._cache.update(t=0, sys=None)
        shutil.rmtree(cls.tmp)

    def req(self, path, method="GET", body=None):
        data = None if body is None else (body if isinstance(body, bytes) else json.dumps(body).encode())
        r = urllib.request.Request(self.base + path, data=data, method=method,
                                   headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(r, timeout=20) as f:
                return f.status, f.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def test_root_is_home(self):
        code, b = self.req("/")
        self.assertEqual(code, 200)
        self.assertIn(b'data-page="home"', b)

    def test_devices_get_put(self):
        code, b = self.req("/hub/devices")
        self.assertEqual(code, 200)
        j = json.loads(b)
        self.assertEqual([d["id"] for d in j["registry"]["devices"]], ["temp", "ac", "light", "air", "rf433"])
        self.assertIn("temp_hum", j["types"])
        reg = j["registry"]
        reg["devices"].append(dev())
        code, b = self.req("/hub/devices", "PUT", reg)
        self.assertEqual(code, 200, b)
        self.assertTrue(os.path.exists(devreg.PATH))
        code, b = self.req("/hub/devices")
        self.assertIn("x2", [d["id"] for d in json.loads(b)["registry"]["devices"]])
        code, b = self.req("/hub/devices?defaults=1")
        self.assertNotIn("x2", [d["id"] for d in json.loads(b)["registry"]["devices"]])
        code, b = self.req("/hub/devices", "PUT", {"devices": [dev(type="nope")]})
        self.assertEqual(code, 400)
        self.assertIn("unknown type", json.loads(b)["error"])
        code, b = self.req("/hub/devices", "PUT", b"{not json")
        self.assertEqual(code, 400)
        code, b = self.req("/hub/devices", "PUT", b"x" * (70 * 1024))
        self.assertEqual(code, 400)
        code, _ = self.req("/hub/devices", "POST", reg)
        self.assertEqual(code, 405)

    def test_status_read_only_and_shape(self):
        code, b = self.req("/hub/status")
        self.assertEqual(code, 200, b)
        j = json.loads(b)
        self.assertEqual(j["devices"]["temp"]["status"], "working")
        self.assertEqual(j["devices"]["light"]["status"], "simulated")
        s = j["system"]
        for k in ("hostname", "lan", "tailscale", "uptime_s", "mem", "disk", "db", "services", "devserver"):
            self.assertIn(k, s)
        self.assertEqual(s["db"]["readings_bytes"], 4096)
        txt = json.dumps(j).lower()
        for bad in ("nodekey", "privatekey", "password", "token", "loginname", "ssid"):
            self.assertNotIn(bad, txt)
        code, _ = self.req("/hub/status", "PUT", {})
        self.assertEqual(code, 405)
        code, _ = self.req("/hub/nope")
        self.assertEqual(code, 404)

    def test_settings_routes(self):
        code, b = self.req("/hub/settings")
        self.assertEqual(code, 200, b)
        j = json.loads(b)
        self.assertEqual(j["temp_live"], {"sample_interval_s": 60, "store_interval_s": 60})
        self.assertTrue(j["temp_locked"])
        code, b = self.req("/hub/settings", "PUT", {"sampling": {"air": {"interval_s": 300}, "temp": {"desired_sample_s": 20}}})
        self.assertEqual(code, 200, b)
        self.assertEqual(json.loads(b)["settings"]["sampling"]["air"]["interval_s"], 300)
        code, b = self.req("/hub/settings", "PUT", {"sampling": {"air": {"interval_s": 1}}})
        self.assertEqual(code, 400)
        code, _ = self.req("/hub/settings", "PUT", b"{x")
        self.assertEqual(code, 400)
        code, _ = self.req("/hub/settings", "POST", {})
        self.assertEqual(code, 405)
        # the dev settings never reach production: no POST /api/config passes the proxy
        code, _ = self.req("/api/config", "POST", {"sample_interval_s": 20})
        self.assertIn(code, (403, 405))

    def test_custom_page_put_and_template(self):
        code, b = self.req("/hub/devices")
        reg = json.loads(b)["registry"]
        reg["devices"].append(page())
        code, b = self.req("/hub/devices", "PUT", reg)
        self.assertEqual(code, 200, b)
        code, b = self.req("/page.html?id=bed")
        self.assertEqual(code, 200)
        self.assertIn(b'data-page="custom"', b)
        reg = json.loads(b"" + self.req("/hub/devices")[1])["registry"]
        reg["devices"] = [d for d in reg["devices"] if d["id"] != "bed"]
        self.assertEqual(self.req("/hub/devices", "PUT", reg)[0], 200)

    def test_api_delete_still_blocked(self):
        code, _ = self.req("/api/delete", "POST", {})
        self.assertEqual(code, 405)
        code, _ = self.req("/api/delete?x=1")
        self.assertEqual(code, 403)


class NavJs(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_nav_js(self):
        import subprocess
        r = subprocess.run(["node", str(HERE / "test_nav.js")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("nav tests passed", r.stdout)


if __name__ == "__main__":
    unittest.main()
