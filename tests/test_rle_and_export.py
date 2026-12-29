"""Tests for RLE text storage, carry-in/downstream evaluation, compaction, and aligned exports."""
import os as _iso_os, sys as _iso_sys; _iso_sys.path.insert(0, _iso_os.path.dirname(_iso_os.path.abspath(__file__))); import isolate  # noqa: E402,F401  test isolation guard
import csv
import io
import os
import sqlite3
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "roomiot"))

import pages
import rollups


class TestRleStorageAndExport(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dbp = os.path.join(self.tmp.name, "history.db")
        with sqlite3.connect(self.dbp) as db:
            rollups.ensure_tables(db)

    def tearDown(self):
        self.tmp.cleanup()

    def test_insert_rle_text_dedup_and_out_of_order(self):
        with sqlite3.connect(self.dbp) as db:
            self.assertTrue(rollups.insert_rle_text(db, "computed_text", 100, "page:p.s", "OFF"))
            self.assertFalse(rollups.insert_rle_text(db, "computed_text", 160, "page:p.s", "OFF"))
            self.assertTrue(rollups.insert_rle_text(db, "computed_text", 220, "page:p.s", "ON"))
            self.assertFalse(rollups.insert_rle_text(db, "computed_text", 280, "page:p.s", "ON"))
            # Out-of-order insert at 150 with "ON" should collapse the redundant 220 "ON"
            self.assertTrue(rollups.insert_rle_text(db, "computed_text", 150, "page:p.s", "ON"))
            rows = db.execute("SELECT ts, text FROM computed_text WHERE ref='page:p.s' ORDER BY ts").fetchall()
            self.assertEqual(rows, [(100, "OFF"), (150, "ON")])

    def test_compact_rle_text_and_prune_anchor(self):
        with sqlite3.connect(self.dbp) as db:
            db.executemany(
                "INSERT INTO computed_text (ts, ref, text) VALUES (?, ?, ?)",
                [
                    (100, "page:light.status", "OFF"),
                    (160, "page:light.status", "OFF"),
                    (220, "page:light.status", "ON"),
                    (280, "page:light.status", "ON"),
                    (340, "page:light.status", "OFF"),
                ],
            )
            db.executemany(
                "INSERT INTO readings_text (ts, ref, text) VALUES (?, ?, ?)",
                [
                    (100, "ens160.air_quality", "Good"),
                    (160, "ens160.air_quality", "Good"),
                    (220, "ens160.air_quality", "Fair"),
                ],
            )
            db.commit()

        st = rollups.compact_rle_text(self.dbp, vacuum=True)
        self.assertEqual(st["computed_text"], {"before": 5, "after": 3, "removed": 2})
        self.assertEqual(st["readings_text"], {"before": 3, "after": 2, "removed": 1})
        # Idempotent second run
        st2 = rollups.compact_rle_text(self.dbp, vacuum=False)
        self.assertEqual(st2["computed_text"]["removed"], 0)
        self.assertEqual(st2["readings_text"]["removed"], 0)

        # Prune keeps the latest RLE anchor strictly before cut
        with sqlite3.connect(self.dbp) as db:
            # cut = 500 -> rows at 100, 220, 340 are all < 500; 340 ("OFF") must survive as anchor
            rollups.prune_old(db, now_ts=500 + 86400, days=1)
            rows = db.execute("SELECT ts, text FROM computed_text WHERE ref='page:light.status' ORDER BY ts").fetchall()
            self.assertEqual(rows, [(340, "OFF")])

    def test_on_new_samples_rle_and_downstream_beyond_max_skew(self):
        page = {
            "id": "rle_p",
            "title": "RLE Page",
            "metrics": [
                {"key": "lux", "tier": "raw", "source": "bh1750.lux", "label": "Lux", "unit": "lx", "digits": 1, "type": "number"},
                {"key": "temp", "tier": "raw", "source": "aht20.temp", "label": "Temp", "unit": "C", "digits": 1, "type": "number"},
                {
                    "key": "light_state",
                    "tier": "computed",
                    "expr": 'def compute(sensors):\n    return "ON" if sensors["bh1750.lux"] > 10 else "OFF"\n',
                    "label": "State",
                    "unit": "",
                    "digits": 1,
                    "type": "text",
                },
                {
                    "key": "summary",
                    "tier": "computed",
                    "expr": 'def compute(sensors):\n    return str(sensors["light_state"]) + ":" + str(round(sensors["aht20.temp"]))\n',
                    "label": "Summary",
                    "unit": "",
                    "digits": 1,
                    "type": "text",
                },
            ],
            "charts": [],
        }
        base = 1700000000
        with sqlite3.connect(self.dbp) as db:
            # Initial sample at base: lux=50 -> ON, temp=25 -> ON:25
            rows0 = [(base, "bh1750.lux", 50.0), (base, "aht20.temp", 25.0)]
            db.executemany("INSERT INTO readings VALUES (?, ?, ?)", rows0)
            rollups.on_new_samples(db, rows0, [], pages_list=[page])

            # 6 hours later (21600s >> max_skew=180): lux stays 55 (light_state stays "ON", NOT rewritten),
            # temp rises to 28 -> summary must still see light_state="ON" and emit "ON:28"!
            t2 = base + 21600
            rows1 = [(t2, "bh1750.lux", 55.0), (t2, "aht20.temp", 28.0)]
            db.executemany("INSERT INTO readings VALUES (?, ?, ?)", rows1)
            rollups.on_new_samples(db, rows1, [], pages_list=[page])

            st_rows = db.execute("SELECT ts, text FROM computed_text WHERE ref='page:rle_p.light_state' ORDER BY ts").fetchall()
            self.assertEqual(st_rows, [(base, "ON")])

            sum_rows = db.execute("SELECT ts, text FROM computed_text WHERE ref='page:rle_p.summary' ORDER BY ts").fetchall()
            self.assertEqual(sum_rows, [(base, "ON:25"), (t2, "ON:28")])

            # query_text_series carry-in: window [base+1000, base+2000] has no change, must carry in "ON" at base+1000
            pts, cnt = rollups.query_text_series(
                db, "page:rle_p.light_state", base + 1000, base + 2000, source_table="computed_text", carry_in=True
            )
            self.assertEqual(pts, [[base + 1000, "ON"]])
            self.assertEqual(cnt, 1)

            # Recompute downstream summary over full history with RLE light_state
            w = rollups.recompute_computed_metric(db, "rle_p", page["metrics"][3], intervals_map={"bh1750": 60, "aht20": 60})
            self.assertEqual(w, 2)
            sum_re = db.execute("SELECT ts, text FROM computed_text WHERE ref='page:rle_p.summary' ORDER BY ts").fetchall()
            self.assertEqual(sum_re, [(base, "ON:25"), (t2, "ON:28")])

    def test_export_raw_rle_expanded_and_aligned_buckets(self):
        # User's exact A/B/C + RLE scenario:
        #   t=100: A=20.5, B=50.0
        #   t=101: C=120.0
        #   RLE state changed to "ON" at t=50 (before frm=90), and to "OFF" at t=101
        page = {
            "id": "exp_p",
            "title": "Export Test",
            "metrics": [
                {"key": "a", "tier": "raw", "source": "s1.a", "label": "A", "unit": "C", "digits": 1, "type": "number"},
                {"key": "b", "tier": "raw", "source": "s1.b", "label": "B", "unit": "%", "digits": 1, "type": "number"},
                {"key": "c", "tier": "raw", "source": "s2.c", "label": "C", "unit": "lx", "digits": 1, "type": "number"},
                {"key": "state", "tier": "computed", "expr": 'def compute(sensors): return "ON"', "label": "State", "unit": "", "digits": 1, "type": "text"},
            ],
            "charts": [],
        }
        base = 1700000400  # divisible by 60 and 300 (1700000400 % 300 == 0)
        with sqlite3.connect(self.dbp) as db:
            # Put RLE seed before frm
            db.execute("INSERT INTO computed_text VALUES (?, 'page:exp_p.state', 'ON')", (base - 50,))
            # Raw samples inside [base, base+600]
            db.executemany("INSERT INTO readings VALUES (?, ?, ?)", [
                (base + 10, "s1.a", 20.5),
                (base + 10, "s1.b", 50.0),
                (base + 11, "s2.c", 120.0),
                # Second minute bucket (base + 60)
                (base + 70, "s1.a", 22.5),
                (base + 80, "s1.a", 24.5),
                # 5-minute bucket 2 (base + 300)
                (base + 310, "s1.a", 30.0),
            ])
            db.execute("INSERT INTO computed_text VALUES (?, 'page:exp_p.state', 'OFF')", (base + 11,))
            rollups.rebuild_rollups_for_ref(db, "s1.a", source_table="readings")
            rollups.rebuild_rollups_for_ref(db, "s1.b", source_table="readings")
            rollups.rebuild_rollups_for_ref(db, "s2.c", source_table="readings")
            db.commit()

        # 1. align=raw on [base, base+20]: A/B at base+10, C at base+11, RLE forward-filled on both!
        raw_csv = pages.export_page_csv(page, frm=base, to=base + 20, db_path=self.dbp, align="raw")
        rows = list(csv.reader(io.StringIO(raw_csv)))
        self.assertEqual(rows[0], ["ts", "a", "b", "c", "state"])
        self.assertEqual(len(rows), 3)  # header + 2 rows (no bogus row at base)
        self.assertEqual(rows[1], [str(base + 10), "20.5", "50.0", "", "ON"])
        self.assertEqual(rows[2], [str(base + 11), "", "", "120.0", "OFF"])

        # 2. align=1m on [base, base+120]: buckets base and base+60
        m1_csv = pages.export_page_csv(page, frm=base, to=base + 120, db_path=self.dbp, align="1m")
        rows_1m = list(csv.reader(io.StringIO(m1_csv)))
        self.assertEqual(rows_1m[0], ["ts", "a", "b", "c", "state"])
        self.assertEqual(len(rows_1m), 3)
        # Bucket base: a=20.5, b=50.0, c=120.0, state as of base+59 is "OFF"
        self.assertEqual(rows_1m[1], [str(base), "20.5", "50.0", "120.0", "OFF"])
        # Bucket base+60: avg(22.5, 24.5) = 23.5, state carried forward "OFF"
        self.assertEqual(rows_1m[2], [str(base + 60), "23.5", "", "", "OFF"])

        # 3. align=5m on [base, base+600]: buckets base and base+300 (from rollups_5m)
        m5_csv = pages.export_page_csv(page, frm=base, to=base + 600, db_path=self.dbp, align="5m")
        rows_5m = list(csv.reader(io.StringIO(m5_csv)))
        self.assertEqual(len(rows_5m), 3)
        self.assertEqual(rows_5m[1][0], str(base))
        self.assertAlmostEqual(float(rows_5m[1][1]), (20.5 + 22.5 + 24.5) / 3.0, places=3)
        self.assertEqual(rows_5m[1][4], "OFF")
        self.assertEqual(rows_5m[2], [str(base + 300), "30.0", "", "", "OFF"])

        # 4. TXT header shows chosen Interval
        txt_5m = pages.export_page_txt(page, frm=base, to=base + 600, db_path=self.dbp, align="5m")
        self.assertIn("Interval: 5 min (aligned)", txt_5m)
        txt_raw = pages.export_page_txt(page, frm=base, to=base + 20, db_path=self.dbp, align="raw")
        self.assertIn("Interval: Raw (RLE expanded)", txt_raw)

        # 5. Invalid align raises ValueError
        with self.assertRaises(ValueError):
            pages.export_page_csv(page, frm=base, to=base + 20, db_path=self.dbp, align="2m")

    def test_sensor_export_rle_and_aligned(self):
        eff = {
            "id": "ens160",
            "readings": [{"key": "eco2", "label": "eCO2", "unit": "ppm", "digits": 0, "type": "number"}],
            "derived": [{"key": "air_quality", "label": "Air Quality", "unit": "", "digits": 0, "type": "text"}],
        }
        base = 1700000400
        with sqlite3.connect(self.dbp) as db:
            db.execute("INSERT INTO readings_text VALUES (?, 'ens160.air_quality', 'Good')", (base - 100,))
            db.execute("INSERT INTO readings VALUES (?, 'ens160.eco2', 420.0)", (base + 5,))
            db.execute("INSERT INTO readings VALUES (?, 'ens160.eco2', 440.0)", (base + 25,))
            db.commit()

        raw_csv = pages.export_sensor_csv(eff, frm=base, to=base + 60, db_path=self.dbp, align="raw")
        rows = list(csv.reader(io.StringIO(raw_csv)))
        self.assertEqual(rows[0], ["ts", "time_taipei", "eco2", "air_quality"])
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[1][2:], ["420.0", "Good"])
        self.assertEqual(rows[2][2:], ["440.0", "Good"])

        m1_csv = pages.export_sensor_csv(eff, frm=base, to=base + 60, db_path=self.dbp, align="1m")
        rows_1m = list(csv.reader(io.StringIO(m1_csv)))
        self.assertEqual(len(rows_1m), 2)
        self.assertEqual(rows_1m[1][0], str(base))
        self.assertEqual(rows_1m[1][2:], ["430.0", "Good"])

        txt_1h = pages.export_sensor_txt(eff, frm=base, to=base + 60, db_path=self.dbp, align="1h")
        self.assertIn("# Interval: 1 hour (aligned)", txt_1h)
        self.assertIn("Good", txt_1h)

    def test_download_modal_has_interval_controls(self):
        with open(os.path.join(ROOT, "static", "download-modal.js"), encoding="utf-8") as f:
            js = f.read()
        for token in ("Interval", "dlmAlign", '"raw"', '"1m"', '"5m"', '"1h"', "&align="):
            self.assertIn(token, js, token)


if __name__ == "__main__":
    unittest.main()
