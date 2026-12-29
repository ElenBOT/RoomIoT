"""t129u/t141u: old Settings/Overview URLs now redirect to Home; controls live in Home Sensors & Pages."""
import os as _iso_os, sys as _iso_sys; _iso_sys.path.insert(0, _iso_os.path.dirname(_iso_os.path.abspath(__file__))); import isolate  # noqa: E402,F401  test isolation guard
import unittest
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8080"


class NoRedir(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def get(path):
    op = urllib.request.build_opener(NoRedir)
    try:
        with op.open(BASE + path, timeout=5) as r:
            return r.status, dict(r.headers), r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read().decode("utf-8", "replace")


class TestT129uSettings(unittest.TestCase):
    def test_old_urls_redirect_to_home(self):
        for p in ("/settings.html", "/overview.html"):
            st, h, _ = get(p)
            self.assertEqual(st, 302, p)
            self.assertEqual(h.get("Location"), "/home.html", p)

    def test_home_has_sensors_and_pages(self):
        st, _, body = get("/home.html")
        self.assertEqual(st, 200)
        self.assertIn('id="gridSensors"', body)
        self.assertIn('id="gridPages"', body)
        self.assertNotIn("overview.html", body)


if __name__ == "__main__":
    unittest.main()
