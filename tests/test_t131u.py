"""t131u/t141u: Overview was removed in t141u; /overview.html and /settings.html redirect to /home.html."""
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
            return r.status, dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers)


class TestT131uOverviewRemoved(unittest.TestCase):
    def test_redirects_to_home(self):
        for p in ("/settings.html", "/overview.html"):
            st, h = get(p)
            self.assertEqual(st, 302, p)
            self.assertEqual(h.get("Location"), "/home.html", p)


if __name__ == "__main__":
    unittest.main()
