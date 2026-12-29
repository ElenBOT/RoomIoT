// Plain-node checks for static/charttypes.js, run by test_charttypes.py.
const assert = require("assert");
const C = require(process.argv[2]);
const auto = () => 600;

assert.strictEqual(C.typeOf({}), "line");
assert.strictEqual(C.typeOf({ type: "constructor" }), "line");
assert.strictEqual(C.lineOpts({}, "a"), null);
assert.strictEqual(C.lineOpts({ series_style: { b: { width: 3 } } }, "a"), null);
assert.strictEqual(C.lineOpts({ style: { width: 2, dash: "dashed" }, series_style: { a: { width: 4 } } }, "a").width, 4);
assert.ok(C.isPanel({ type: "pie" }) && !C.isPanel({ type: "bar" }));

const t0 = C.bucketStart(1700000000, 900);
const pts = [[t0, 2], [t0 + 60, 6], [t0 + 120, 4], [t0 + 900, -3], [t0 + 960, null]];
const v = (agg) => C.barBuckets(pts, 900, agg, t0, t0 + 1800).map((q) => q.v);
assert.deepStrictEqual(v("avg"), [4, -3]);
assert.deepStrictEqual(v("min"), [2, -3]);
assert.deepStrictEqual(v("max"), [6, -3]);
assert.deepStrictEqual(v("last"), [4, -3]);
assert.deepStrictEqual(C.barBuckets([[t0, 2, 1, 9]], 900, "max", t0, t0 + 900)[0].v, 9);
assert.strictEqual(C.bucketStart(C.bucketStart(1700000000, 86400) + 5, 86400), C.bucketStart(1700000000, 86400));
assert.strictEqual(new Date(C.bucketStart(1700000000, 86400) * 1000).getHours(), 0);
assert.ok(C.barBucket(30 * 86400, 300, auto, 0) >= 7200);
assert.strictEqual(C.barBucket(7200, 300, auto, 1800), 1800);

const S = [{ axisIdx: 0, pts }, { axisIdx: 0, pts }];
let m = C.barModel(S, t0, t0 + 1800, C.opts({ type: "bar", style: { bucket: 900, layout: "stack" } }), auto);
assert.deepStrictEqual([m.list[1].bars[0].y0, m.list[1].bars[0].y1], [4, 8]);
assert.ok(m.range(0)[0] < -6 && m.range(0)[1] > 8);
assert.strictEqual(m.near(t0 + 1000), t0 + 900);
m = C.barModel([{ axisIdx: 0, pts: [[t0, 20], [t0 + 900, 22]] }], t0, t0 + 1800, C.opts({ type: "bar", style: { zero: false } }), auto);
assert.ok(m.range(0)[0] > 19);
assert.strictEqual(m.range(1), null);

const E = (key, vals, extra) => ({ metric: Object.assign({ key, label: key, unit: "W", color: "#ff0000", type: "number" }, extra), pts: vals.map((x, i) => [100 + i * 10, x]), latest: null });
let p = C.pieShares([E("a", [1, 2]), E("b", [4, 5]), E("c", [-1]), E("d", [0]), E("e", ["ON"]), E("f", [null])], "avg", 0, 1000, false);
assert.strictEqual(p.total, 6);
assert.deepStrictEqual(p.slices.map((s) => s.share), [0.25, 0.75, 0]);
assert.notStrictEqual(p.slices[0].color, p.slices[1].color);
assert.strictEqual(p.notes.length, 3);
assert.strictEqual(p.unit, "W");
assert.strictEqual(C.pieShares([E("a", [-2])], "avg", 0, 1000).empty, "Only negative values");
assert.strictEqual(C.pieShares([E("a", [0])], "avg", 0, 1000).empty, "All values are zero");
assert.strictEqual(C.pieShares([E("a", [1])], "avg", 5000, 6000).empty, "No data");
assert.strictEqual(C.pieShares([E("a", ["x"])], "avg", 0, 1000).empty, "Needs numeric metrics");
const live = Object.assign(E("a", [1, 2]), { latest: { ts: 200, value: 9 } });
assert.strictEqual(C.pieShares([live], "latest", 0, 1000, true).total, 9);
assert.strictEqual(C.pieShares([live], "latest", 0, 1000, false).total, 2);
assert.strictEqual(C.pieShares([E("a", [1]), E("b", [1], { unit: "V" })], "max", 0, 1000).unit, null);
const many = C.pieShares(Array.from({ length: 12 }, (_, i) => E("k" + i, [i + 1])), "avg", 0, 1000);
assert.strictEqual(many.slices.length, 8);
assert.strictEqual(many.slices[7].label, "Other (5)");

p = C.pieTime({ metric: { key: "s", type: "number" }, pts: [[0, "Off"], [1300, "On"]] }, 1000, 2000);
assert.deepStrictEqual(p.slices.map((s) => [s.label, s.value]), [["On", 700], ["Off", 300]]);
const b = C.timeShares([[0, true], [60, false], [120, false], [20000, true]], { type: "bool" }, 0, 20060, false);
assert.strictEqual(b.get("True"), 120);
assert.strictEqual(b.get("False"), 3660);
assert.strictEqual(C.pieTime({ metric: { key: "s" }, pts: [] }, 0, 10).empty, "No data");
assert.strictEqual(C.fmtDur(5400), "1h 30m");

["javascript:alert(1)", "JaVaScRiPt:alert(1)", "data:text/html,x", "//evil.test", "/\\evil.test", "java\tscript:x", "vbscript:x"].forEach((u) => assert.strictEqual(C.safeHref(u), null, u));
["https://example.com/a?b=1", "/home", "page.html?id=x"].forEach((u) => assert.strictEqual(C.safeHref(u), u));
const doc = C.parseText("# T\n<script>x<\/script>\n**a {{t.avg}}** [l](javascript:alert)\n\n- one\n- two\n---\n1. n");
assert.deepStrictEqual(doc.map((d) => d.t), ["h", "p", "ul", "hr", "ol"]);
assert.deepStrictEqual(doc[1].lines[0], [{ t: "s", v: "<script>x<\/script>" }]);
assert.deepStrictEqual(doc[1].lines[1][0].c[1], { t: "m", key: "t", agg: "avg" });
assert.ok(!JSON.stringify(doc).includes('"href"'));
assert.deepStrictEqual(C.textRefs("{{a}} {{ b.max }} {{c.nope}}"), [["a", "latest"], ["b", "max"]]);

const dense = Array.from({ length: 2000 }, (_, i) => [i, 1]);
const mk = C.markerPoints(dense, (t) => t / 4, 3, false, 0, 500);
assert.ok(mk.length > 10 && mk.length <= 50);
console.log(JSON.stringify({ DEFAULTS: C.DEFAULTS, BUCKETS: C.BUCKETS }));
