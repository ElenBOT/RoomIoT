"""t112u: sidebar last section fills page height; text-size preview removed; custom font-size presets."""
import os as _iso_os, sys as _iso_sys; _iso_sys.path.insert(0, _iso_os.path.dirname(_iso_os.path.abspath(__file__))); import isolate  # noqa: E402,F401  test isolation guard
from pathlib import Path
import unittest

S = Path(__file__).resolve().parent.parent / "static"


def rd(n):
    return (S / n).read_text(encoding="utf-8")


class TestT112u(unittest.TestCase):
    def test_sidebar_last_section_stretches(self):
        css = rd("page.css")
        self.assertIn('body[data-page="custom"] .panel > .grp:last-child{flex:1 0 auto}', css)
        self.assertIn('body[data-page="custom"] .panel > .grp{flex-shrink:0}', css)
        self.assertIn("overflow-y:auto", rd("common.css"))

    def test_preview_removed(self):
        self.assertNotIn("fs-smp", rd("fonts.js"))
        self.assertNotIn("fs-smp", rd("fonts.css"))

    def test_preset_buttons_and_custom_presets(self):
        html = rd("page.html")
        self.assertIn('id="fontPresets"', html)
        self.assertNotIn('id="fontSel"', html)
        js = rd("fonts.js")
        self.assertIn("fontPresets", js)
        css = rd("fonts.css")
        self.assertIn(".fs-presets button.on{", css)


if __name__ == "__main__":
    unittest.main()
