"""t60u: the app ships English only. No CJK character may appear in shipped UI text.

Scanned: static/ (js, html, css), the server modules (*.py, ctl/*.py), docs/sensor-definitions-legacy.md and docs/.
Not scanned: tests/ (they hold Chinese *user data* on purpose, to prove it is preserved)
and backup/, sensors/, data/ (runtime data). ALLOW lists the only exceptions."""
import os as _iso_os, sys as _iso_sys; _iso_sys.path.insert(0, _iso_os.path.dirname(_iso_os.path.abspath(__file__))); import isolate  # noqa: E402,F401  test isolation guard
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CJK = re.compile("[\u3000-\u9fff\uff00-\uffef]")
SCAN_EXT = (".js", ".html", ".css", ".py", ".md", ".json", ".sh")
# path (relative to ROOT) -> why raw CJK is allowed there. Keep this empty unless there is a real reason:
# user data and fallback font NAMES are plain ASCII ("Noto Sans TC"), migration keys use \u escapes.
ALLOW = {}


def shipped_files():
    out = []
    for base in ("static", "roomiot", "docs"):
        for dp, dn, fn in os.walk(os.path.join(ROOT, base)):
            dn[:] = [d for d in dn if d != "__pycache__"]
            out += [os.path.join(dp, f) for f in fn if f.endswith(SCAN_EXT)]
    for f in os.listdir(ROOT):
        if f.endswith((".py", ".md", ".sh")):
            out.append(os.path.join(ROOT, f))
    return sorted(out)


class EnglishOnly(unittest.TestCase):
    def test_no_cjk_in_shipped_files(self):
        bad = []
        for p in shipped_files():
            rel = os.path.relpath(p, ROOT)
            if rel in ALLOW:
                continue
            with open(p, encoding="utf-8") as f:
                for n, line in enumerate(f, 1):
                    if CJK.search(line):
                        bad.append("%s:%d: %s" % (rel, n, line.strip()[:90]))
        self.assertEqual(bad, [], "Chinese text found in shipped files:\n" + "\n".join(bad[:30]))

    def test_no_zh_locale_tags_in_scripts(self):
        sd = os.path.join(ROOT, "static")
        for f in sorted(os.listdir(sd)):
            if f.endswith((".js", ".css")):
                with open(os.path.join(sd, f), encoding="utf-8") as fh:
                    t = fh.read()
                self.assertNotRegex(t, r"zh-(Hant|Hans|TW|CN)", f)

    def test_every_page_is_lang_en_with_only_the_en_option(self):
        sd = os.path.join(ROOT, "static")
        pages = [f for f in os.listdir(sd) if f.endswith(".html")]
        self.assertTrue(len(pages) >= 7)
        for f in pages:
            with open(os.path.join(sd, f), encoding="utf-8") as fh:
                t = fh.read()
            self.assertIn('<html lang="en"', t, f)
            self.assertNotIn("zh-Hant", t, f)
            if 'id="langSel"' in t:
                self.assertIn('<script src="i18n.js"></script>', t, f)
                opts = re.findall(r'<option value="([^"]+)"', t[t.index('id="langSel"'):t.index("</select>", t.index('id="langSel"'))])
                self.assertEqual(opts, ["en"], f)

    def test_server_messages_are_english(self):
        import os as _os, sys as _sys  # backend modules live in roomiot/
        _sys.path.insert(0, _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))), "roomiot"))
        import drivers as D
        import hardware as H
        with self.assertRaises(D.DriverError) as cm:
            D.update_prefs("nonexistent_sensor_xyz", {})
        self.assertFalse(CJK.search(str(cm.exception)))
        for e in D.effective_all():
            self.assertFalse(CJK.search(repr(e.get("name", ""))), e["id"])
        self.assertFalse(CJK.search(repr(H.PROTOCOL_ORDER)))

    def test_node_ui_tests(self):
        import shutil
        import subprocess
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        for t in ("test_i18n.js", "test_sensors_ui.js", "test_t61u.js"):
            r = subprocess.run([node, os.path.join(ROOT, "tests", t)], capture_output=True, text=True, timeout=120)
            self.assertEqual(r.returncode, 0, t + "\n" + r.stdout[-800:] + r.stderr[-800:])


if __name__ == "__main__":
    unittest.main()
