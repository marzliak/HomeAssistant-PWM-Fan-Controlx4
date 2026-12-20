const test = require("node:test"),
  assert = require("node:assert/strict");
const { command, points } = require("./fan-web.js");
test("only generate allowed requests for this channel", () => {
  assert.equal(command(4, "speed", 45), "/fan/Fan%204/turn_on?speed_level=45");
  assert.equal(command(1, "off"), "/fan/Fan%201/turn_off");
  assert.equal(
    command(2, "source", "Temp C"),
    "/select/Fan%202%20Temp%20Source%20F2-Src/set?option=Temp%20C",
  );
  assert.equal(
    command(3, "low", 25),
    "/number/Fan%203%20Start%20Temp%20T-Min/set?value=25",
  );
  for (const args of [
    [1, "speed", 0],
    [5, "off"],
    [1, "source", "Temp B&x"],
    [2, "low", 61],
    [1, "on", "str"],
    [3, "max", NaN],
  ])
    assert.throws(() => command(...args));
});
test("configured response includes cutoff and minimum, rejects bad input", () => {
  assert.deepEqual(points(30, 50, 15, 100), [
    [10, 0],
    [30, 0],
    [30, 15],
    [50, 100],
    [90, 100],
  ]);
  for (const a of [
    [30, 30, 20, 50],
    [30, 50, 70, 10],
    [null, 50, 0, 100],
    [30, NaN, 10, 90],
  ])
    assert.equal(points(...a), null);
});
