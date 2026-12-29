"""t117u: UI polish - no page emojis, editable derived Reading ID, tinted Value block,
compact + Derived button, Back to Home on Manage sensors."""
import os as _iso_os, sys as _iso_sys; _iso_sys.path.insert(0, _iso_os.path.dirname(_iso_os.path.abspath(__file__))); import isolate  # noqa: E402,F401  test isolation guard
import json
import re
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
S = ROOT / "static"
BASE = "http://127.0.0.1:8080"
EMOJI = re.compile("[\U0001F300-\U0001FAFF\u2600-\u26FF\u2700-\u27BF]")


def rd(n):
    return (S / n).read_text(encoding="utf-8")


def req(path, method="GET", body=None):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(BASE + path, data=data, method=method,
                               headers={"Content-Type": "application/json"} if data else {})
    try:
        with urllib.request.urlopen(r, timeout=15) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def rule(css, sel):
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", css):
        if sel in [x.strip() for x in m.group(1).split(",")]:
            return m.group(2)
    return ""


class NoPageEmoji(unittest.TestCase):
    def test_sidebar_and_home(self):
        js = rd("page-editor.js")
        self.assertNotIn('(p.icon ? p.icon + " " : "")', js)
        self.assertFalse(EMOJI.search(rd("home-pages.js")), "home-pages.js emoji")
        self.assertNotIn("p.icon", rd("home-pages.js"))


class SensorsPolish(unittest.TestCase):
    def test_editable_reading_id(self):
        # t118u: Readings table now uses the shared Metrics table DOM/CSS
        js = rd("sensors.js")
        self.assertIn('inp.readOnly=true', js)
        self.assertIn("RID_RE.test(nk)", js)
        css = rd("metrics-table.css")
        self.assertIn("border-radius: 5px", css)

    def test_value_block_no_pencil(self):
        css = rd("sensors.css") + rd("metrics-table.css")
        self.assertNotIn("✎", css)
        self.assertNotIn(".sd-vbtn::after", css)
        v = rule(rd("metrics-table.css"), ".pe-src-btn.pe-derived-btn")
        for decl in ("justify-content:center", "background:#ccfbf1", "color:#0f766e"):
            self.assertIn(decl, v.replace(" ", ""))
        self.assertIn("background:#ccfbf1", rule(rd("common.css"), ".pe-tier-derived").replace(" ", ""))

    def test_add_derived_font(self):
        r = rule(rd("sensors.css"), "#sdAddDerived").replace(" ", "")
        self.assertIn("font-size:13px", r)
        self.assertNotIn("font-size:16px", r)

    def test_back_to_home(self):
        html = rd("sensors.html")
        # t146u: Back to Home is in the sensor detail top bar (built by sensors.js), before Delete sensor / Save changes / Cancel
        js = rd("sensors.js")
        self.assertIn('back.id="sdBackHome"', js)
        acts = js[js.index('const acts=el("div","pe-actions sd-actions")'):]
        acts = acts[:acts.index("head.appendChild(acts)")]
        self.assertIn('back.href="home.html"', acts)
        self.assertIn("sdLiveSec", js)
        for b in ("sdDeleteBtn", "sdSaveBtn", "sdCancelBtn"):
            self.assertIn(b, acts)
        self.assertLess(acts.index("sdBackHome"), acts.index("sdDeleteBtn"))
        self.assertIn("border-radius:7px", rule(rd("sensors.css"), "a.navbtn"))

    def test_legacy_dict_survives_rename(self):
        import sys
        import os as _os, sys as _sys  # backend modules live in roomiot/
        _sys.path.insert(0, _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))), "roomiot"))
        sys.path.insert(0, str(ROOT))
        import derivepy
        code = 'def derive(raw):\n    return {"feels_like": raw["temp"] + 1}\n'
        # t118u: per-reading code returns a single value; dict returns are rejected
        with self.assertRaises(derivepy.DeriveError):
            derivepy.run_reading(code, {"temp": 20.0}, ["temp"], "renamed", ["feels_like"])


class Live(unittest.TestCase):
    def test_pages_and_guards(self):
        for p in ("/home.html", "/sensors.html?id=aht20", "/page-editor.html?id=temp-humidity"):
            self.assertEqual(req(p)[0], 200, p)
        self.assertIn("page-editor", req("/sensors.html")[1])
        self.assertEqual(req("/api/delete", "POST")[0], 405)
        self.assertEqual(req("/api/delete")[0], 403)


if __name__ == "__main__":
    unittest.main()
