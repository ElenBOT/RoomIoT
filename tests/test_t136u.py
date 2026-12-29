"""t136u: Manage pages Layouts (one row: Name, cols, rows, auto icon, default, up, down, x; chart titles in
cells; each cols x rows once, blocked in UI and server), Overview pages list as wide as Sensor schedule,
and per-page Sensor dependency (GET /hub/pages/<id>/deps) with storage estimates."""
import os as _iso_os, sys as _iso_sys; _iso_sys.path.insert(0, _iso_os.path.dirname(_iso_os.path.abspath(__file__))); import isolate  # noqa: E402,F401  test isolation guard
import copy
import json
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
S = ROOT / "static"
BASE = "http://127.0.0.1:8080"


def rd(n):
    return (S / n).read_text(encoding="utf-8")


def req(path, method="GET", body=None):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(BASE + path, method=method, data=data,
                               headers={"Content-Type": "application/json"} if data else {})
    try:
        with urllib.request.urlopen(r, timeout=30) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def page(pid):
    st, b = req("/hub/pages/" + pid)
    assert st == 200
    j = json.loads(b)
    return j.get("page", j)


class TestT136uLayouts(unittest.TestCase):
    def test_duplicate_shape_rejected_by_server(self):
        pid = "temp-humidity"
        before = page(pid)
        bad = copy.deepcopy(before)
        lay = copy.deepcopy(bad["layouts"][0])
        lay["id"] = "dup_test"
        lay["name"] = "Dup"
        bad["layouts"].append(lay)
        st, b = req("/hub/pages/" + pid, "PUT", bad)
        self.assertEqual(st, 400, b)
        self.assertIn("duplicate layout size", json.loads(b).get("error", ""))
        self.assertEqual(page(pid)["layouts"], before["layouts"], "rejected save must not change the page")

    def test_existing_pages_have_unique_shapes(self):
        st, b = req("/hub/pages")
        for p in json.loads(b)["pages"]:
            shapes = [(l["cols"], l["rows"]) for l in p["layouts"]]
            self.assertEqual(len(shapes), len(set(shapes)), p["id"])

    def test_layout_editor_markup(self):
        js = rd("page-editor.js")
        for need in ("layoutShapeDups", "refreshLayoutDupState", "layoutGridIcon",
                     'inp.type = "number"', "ch.title || ch.id", "confirmDelete(\"layout\""):
            self.assertIn(need, js, need)
        self.assertNotIn('inpLayId.dataset.field = "layout-id"', js)
        self.assertNotIn("pe-icon-bar", js)




class TestT136uDeps(unittest.TestCase):
    EXPECT = {"temp-humidity": {"aht20"}, "light": {"bh1750"}, "air-quality": {"ens160"},
              "aht21-combo": {"aht20", "aht21"}}

    def test_deps_per_page(self):
        for pid, want in {"temp-humidity": {"aht20"}, "light": {"bh1750"}, "air-quality": {"ens160"}}.items():
            st, b = req("/hub/pages/" + pid + "/deps")
            self.assertEqual(st, 200, (pid, b))
            j = json.loads(b)
            self.assertTrue(want.issubset({s["id"] for s in j["sensors"]}), (pid, j["sensors"]))
            for s in j["sensors"]:
                self.assertGreater(s["interval_s"], 0)
                self.assertGreater(s["kb_per_day"], 0)
                self.assertGreater(s["mb_per_month"], 0)
                self.assertAlmostEqual(s["mb_per_month"], s["bytes_per_day"] * 30 / 1048576, places=2)
                self.assertNotIn(pid, [o["id"] for o in s["other_pages"]])
            self.assertGreaterEqual(j["db_total"]["kb_per_day"], j["page_total"]["kb_per_day"])
        st, _ = req("/hub/pages/nope/deps")
        self.assertEqual(st, 404)

    def test_shared_sensor_lists_other_pages(self):
        j = json.loads(req("/hub/pages/temp-humidity/deps")[1])
        a = next(s for s in j["sensors"] if s["id"] == "aht20")
        self.assertIsInstance(a["other_pages"], list)
        self.assertEqual(a["stored_rows_per_sample"], 3)      # temp, hum + derived feels_like, stored for the whole sensor

    def test_storage_measured(self):
        j = json.loads(req("/hub/pages/light/deps")[1])
        st = j["storage"]
        self.assertGreater(st["rows_num"], 0)
        self.assertTrue(20 < st["bytes_per_row_num"] < 200, st)

    def test_deps_ui_present(self):
        html = rd("page-editor.html")
        self.assertIn('id="peDeps"', html)
        self.assertIn("Sensor dependency", html)
        self.assertIn("/deps", rd("page-editor.js"))
        self.assertIn("/prefs", rd("page-editor.js"))

    def test_delete_still_blocked(self):
        self.assertEqual(req("/api/delete", "POST")[0], 405)
        self.assertEqual(req("/api/delete", "GET")[0], 403)


if __name__ == "__main__":
    unittest.main()
