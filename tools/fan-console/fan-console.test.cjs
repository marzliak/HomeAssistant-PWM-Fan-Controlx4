const test = require("node:test");
test("English UI includes accessible controls and empty states", () => {
  const src = require("node:fs").readFileSync(
    require.resolve("./fan-console.js"),
    "utf8",
  );
  for (const label of [
    "Fans and thermal curves",
    "Toggle fan",
    "Temperature source",
    "No reading",
    "Speed history",
    "Check curve limits",
  ]) {
    assert.ok(src.includes(label), label);
  }
});
const assert = require("node:assert/strict");
const { ids, curve } = require("./fan-console.js");
test("board and channel isolation", () => {
  const all = ["alpha", "beta"].flatMap((b) =>
    [1, 2, 3, 4].flatMap((i) => Object.values(ids(b, i))),
  );
  assert.equal(new Set(all).size, 56);
  assert.equal(ids("beta", 4).source, "select.beta_fan_4_temp_source_f4_src");
  assert.throws(() => ids("beta", 5));
});
test("plot respects cut-off and invalid data", () => {
  assert.deepEqual(curve(30, 50, 20, 90), [
    [10, 0],
    [30, 0],
    [30, 20],
    [50, 90],
    [60, 90],
  ]);
  for (const vals of [
    [30, 30, 10, 90],
    [30, 50, 80, 20],
    [NaN, 50, 0, 100],
    [30, 50, 0, 101],
  ])
    assert.equal(curve(...vals), null);
});
test("high temperature range", () =>
  assert.equal(curve(40, 90, 0, 100).at(-1)[0], 90));
