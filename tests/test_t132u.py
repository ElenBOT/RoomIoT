"""t132u: shared download modal (Overview rows + page header, icon-only buttons) and the export
endpoint's multi-selection (sel=1, chart=<id>, axis=<chart_id>:<axis_no 1-based>) and format=csv|txt."""
import os as _iso_os, sys as _iso_sys; _iso_sys.path.insert(0, _iso_os.path.dirname(_iso_os.path.abspath(__file__))); import isolate  # noqa: E402,F401  test isolation guard
import csv
import io
import json
import re
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
S = ROOT / "static"
BASE = "http://127.0.0.1:8080"


def rd(n):
    return (S / n).read_text(encoding="utf-8")


def get(path, method="GET"):
    req = urllib.request.Request(BASE + path, method=method)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, dict(r.headers), r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read().decode("utf-8", "replace")


def csv_cols(text):
    return next(csv.reader(io.StringIO(text)))


def page(pid):
    st, _, body = get("/hub/pages/" + pid)
    assert st == 200
    j = json.loads(body)
    return j.get("page", j)


def axis_keys(p, cid, no):
    c = next(c for c in p["charts"] if c["id"] == cid)
    return list(c["axes"][no - 1].get("metrics") or [])


def chart_keys(p, cid):
    c = next(c for c in p["charts"] if c["id"] == cid)
    return [k for a in c["axes"] for k in a.get("metrics") or []]


class TestT132uEndpoint(unittest.TestCase):
    PID = "temp-humidity"

    def setUp(self):
        self.p = page(self.PID)
        self.all = [m["key"] for m in self.p["metrics"]]
        self.frm = int(time.time()) - 6 * 3600

    def order(self, keys):
        return [k for k in self.all if k in keys]

    def test_multi_axes_csv_merged_on_one_timestamp_column(self):
        st, h, body = get("/hub/pages/%s/export?from=%d&sel=1&axis=temp:1&axis=merged:2&format=csv" % (self.PID, self.frm))
        self.assertEqual(st, 200)
        want = self.order(axis_keys(self.p, "temp", 1) + axis_keys(self.p, "merged", 2))
        self.assertEqual(csv_cols(body), ["ts"] + want)
        self.assertIn("text/csv", h.get("Content-Type", ""))
        self.assertIn('filename="temp-humidity-selection.csv"', h.get("Content-Disposition", ""))
        rows = list(csv.reader(io.StringIO(body)))[1:]
        self.assertTrue(rows)
        ts = [int(r[0]) for r in rows]
        self.assertEqual(ts, sorted(set(ts)), "one row per timestamp, ascending")
        self.assertGreaterEqual(ts[0], self.frm)

    def test_multi_charts_and_comma_lists(self):
        st, _, body = get("/hub/pages/%s/export?from=%d&chart=temp&chart=hum" % (self.PID, self.frm))
        self.assertEqual(st, 200)
        self.assertEqual(csv_cols(body), ["ts"] + self.order(chart_keys(self.p, "temp") + chart_keys(self.p, "hum")))
        st, _, body2 = get("/hub/pages/%s/export?from=%d&sel=1&chart=temp,hum" % (self.PID, self.frm))
        self.assertEqual(st, 200)
        self.assertEqual(csv_cols(body2), csv_cols(body))
        st, _, body3 = get("/hub/pages/%s/export?from=%d&axis=temp:1,hum:1" % (self.PID, self.frm))
        self.assertEqual(st, 200)
        self.assertEqual(csv_cols(body3), ["ts"] + self.order(axis_keys(self.p, "temp", 1) + axis_keys(self.p, "hum", 1)))

    def test_txt_format(self):
        st, h, body = get("/hub/pages/%s/export?from=%d&sel=1&axis=temp:1&axis=merged:2&format=txt" % (self.PID, self.frm))
        self.assertEqual(st, 200)
        self.assertIn("text/plain", h.get("Content-Type", ""))
        self.assertIn('filename="temp-humidity-selection.txt"', h.get("Content-Disposition", ""))
        lines = body.splitlines()
        self.assertTrue(lines[0].startswith("# Room IoT export: "))
        self.assertIn(self.p["title"], lines[0])
        self.assertTrue(lines[1].startswith("# Range: "))
        self.assertIn("Asia/Taipei", lines[1])
        self.assertRegex(lines[1], r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d")
        head = next(l for l in lines if not l.startswith("#"))
        self.assertIn("time (Asia/Taipei)", head)
        self.assertIn("Temperature & Humidity / Humidity: Humidity", head)
        data = [l for l in lines[lines.index(head) + 1:] if l and re.match(r"^\s*\d{10}\s", l)]
        self.assertTrue(data)
        self.assertRegex(data[0], r"^\s*\d{10}\s+\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\s")
        # fixed-width: every data line ends its first value column at the same place is not required,
        # but the timestamp columns line up
        self.assertEqual(len({l.index("  ") for l in data[:20]}), 1)

    def test_txt_whole_page_lists_units(self):
        st, h, body = get("/hub/pages/light/export?format=txt")
        self.assertEqual(st, 200)
        self.assertIn('filename="light.txt"', h.get("Content-Disposition", ""))
        self.assertIn("lx", body.splitlines()[5])

    def test_bad_ids_rejected(self):
        for q in ("?sel=1&chart=1bad", "?sel=1&chart=a-b", "?axis=1x:1", "?axis=temp:0", "?axis=temp:9",
                  "?axis=nope:1", "?axis=temp:x", "?sel=1&axis=temp", "?sel=1", "?format=xml",
                  "?sel=1&chart=" + "a%20b"):
            st, _, body = get("/hub/pages/%s/export%s" % (self.PID, q))
            self.assertEqual(st, 400, q)
            self.assertFalse(json.loads(body)["ok"], q)

    def test_backward_compatible(self):
        st, h, body = get("/hub/pages/%s/export?from=%d" % (self.PID, self.frm))
        self.assertEqual(st, 200)
        self.assertEqual(csv_cols(body), ["ts"] + self.all)
        self.assertIn('filename="temp-humidity.csv"', h.get("Content-Disposition", ""))
        st, h, body = get("/hub/pages/%s/export?from=%d&chart=merged" % (self.PID, self.frm))
        self.assertEqual(csv_cols(body), ["ts"] + self.order(chart_keys(self.p, "merged")))
        self.assertIn('filename="temp-humidity-merged.csv"', h.get("Content-Disposition", ""))
        st, h, body = get("/hub/pages/%s/export?from=%d&chart=merged&axis=1" % (self.PID, self.frm))
        self.assertEqual(csv_cols(body), ["ts"] + self.order(axis_keys(self.p, "merged", 2)))
        self.assertIn('filename="temp-humidity-merged-axis2.csv"', h.get("Content-Disposition", ""))
        for q in ("?chart=nope", "?chart=merged&axis=9", "?axis=0", "?chart=merged&axis=x"):
            self.assertEqual(get("/hub/pages/%s/export%s" % (self.PID, q))[0], 400, q)

    def test_legacy_scope_with_txt(self):
        st, h, body = get("/hub/pages/%s/export?chart=merged&axis=0&format=txt" % self.PID)
        self.assertEqual(st, 200)
        self.assertIn('filename="temp-humidity-merged-axis1.txt"', h.get("Content-Disposition", ""))

    def test_export_is_full_resolution(self):
        st, _, body = get("/hub/pages/%s/export?from=0" % self.PID)
        self.assertEqual(st, 200)
        n = len(body.strip().splitlines()) - 1
        st, _, d = get("/hub/pages/%s/data?from=0&max_pts=50" % self.PID)
        self.assertGreater(n, 6000, "an All export must not be thinned to 6000 points")

    def test_delete_still_blocked(self):
        self.assertEqual(get("/api/delete", "POST")[0], 405)
        self.assertEqual(get("/api/delete", "GET")[0], 403)


class TestT132uStatic(unittest.TestCase):
    def test_overview_icon_only_buttons_and_no_shared_range(self):
        _, _, html = get("/overview.html")
        self.assertIn('src="download-modal.js"', html)
        self.assertIn('href="download-modal.css"', html)
        self.assertNotIn('id="dlRange"', html)
        self.assertNotIn("Download range", html)
        js = rd("home-pages.js")
        self.assertIn("RoomDownload.makeButton", js)
        self.assertIn("RoomDownload.open({ pageId: p.id, preset: 86400", js)
        for bad in ("pgdl", "dlRange", "Everything on this page", "Whole chart", '"Download"'):
            self.assertNotIn(bad, js, bad)
        self.assertNotIn("pgdl", rd("home.css"))

    def test_page_header_icon_and_modal(self):
        _, _, html = get("/page.html?id=temp-humidity")
        m = re.search(r'<button[^>]*id="pgDlBtn"[^>]*>(.*?)</button>', html, re.S)
        self.assertTrue(m)
        self.assertIn("<svg", m.group(1))
        inner = re.sub(r"<svg.*?</svg>", "", m.group(1), flags=re.S)
        self.assertEqual(inner.strip(), "", "icon-only button")
        self.assertIn('aria-label="Download"', m.group(0))
        self.assertIn('src="download-modal.js"', html)
        self.assertIn('id="exportCsvBtn"', html)
        js = rd("page.js")
        self.assertIn("RoomDownload.open(opts)", js)

    def test_modal_component(self):
        js = rd("download-modal.js")
        for need in ("Select all", "indeterminate", "dlmFmt", '"csv"', '"txt"', "Cancel", '"Escape"', "dlmScrim",
                     "1hr", "6hr", "1d", "7d", "1mon", "ALL", "Apply", "sel=1", "&format=", "disabled"):
            self.assertIn(need, js, need)
        css = rd("download-modal.css")
        # t133u: square corners except the time range, which copies the rounded sidebar picker
        body = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
        for sel, decl in re.findall(r"([^{}]+)\{([^{}]*)\}", body):
            for r in re.findall(r"border-radius:\s*([^;}]+);", decl):
                if r.strip() != "0":
                    self.assertIn("rangebox", sel + " ", sel)


if __name__ == "__main__":
    unittest.main()
