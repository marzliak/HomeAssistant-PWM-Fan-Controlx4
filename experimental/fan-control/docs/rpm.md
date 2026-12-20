# Experimental RPM controller

`../rpm.h` is a self-contained, header-only C++17 controller in namespace `yuaxi`.
Use a separate `Rpm` instance per fan channel. It has fixed-size storage, no heap
allocation, exceptions, hardware I/O, global mutable state, sleeps, or ESPHome
dependencies. The intended integration is ESPHome 2026.6.5 English V2, but this
module has only been host-tested; it does not modify or configure that firmware.

## Required public contract

- `struct RpmResult { float pwm; bool limited; bool missing; };`
- `void Rpm::reset();`
- `RpmResult Rpm::tick(uint32_t now, bool enabled, float target, float rpm,
  bool fresh, float fallback, bool freeze, float min_pwm = 15.0f,
  float max_pwm = 100.0f);`

PWM values are percentage points, RPM values are revolutions per minute, and
`now` is monotonic unsigned 32-bit milliseconds. Unsigned subtraction handles
clock rollover. Calls must be in chronological order, without an unobserved full
32-bit clock cycle; this is not a clock-reversal detector.

`tick` alone advances runtime control. `reset` explicitly clears all history and
the optional calibration table. Configuration is explicit and does not depend
on time. Instances are not thread-safe: serialize calls for an instance, including
configuration/reset, if the ESP32's two cores can access it.

### Modes and result flags

- Disabled: clear runtime history and immediately pass manual `fallback`, limited
  only to 0..100. Active-mode bounds do not restrict manual mode.
- Enabled with `target == 0`: immediately return zero and clear runtime history,
  even while frozen or with invalid telemetry. This is an explicit RPM stop.
- Entering RPM mode or recovering tach: start at bounded `fallback` without a
  proportional kick. Supply the previous applied manual PWM for bumpless entry.
- Positive target: regulate within normalized active bounds. Nonfinite bounds use
  15/100 respectively; bounds are clipped to 0..100 and swapped if reversed.
  Equal bounds fix the output. The default lower limit is not hardware calibration.
- Nonfinite fallback becomes 100 before clamping. Negative/nonfinite target is
  invalid, not a stop, and returns bounded fallback with `missing = true`.
- `limited` means a requested output was clipped by sanitation, an active bound,
  or the feedback slew limit on this call. It is not a latched alarm, and does not
  indicate whether the fan physically reached its target.
- `missing` means feedback is unavailable/unusable (or the target is invalid).
  It is false in disabled and explicit-stop modes. A valid zero RPM is usable
  feedback, not missing telemetry; stall detection belongs to the supervisor.

### Tach timing, missing feedback, and freeze

Set `fresh` only when a new tach measurement arrives, normally every 4000 ms.
Between samples the controller holds its PWM, ignoring the supplied `rpm` value;
it still checks staleness and new bounds on every tick. There is no integration
from repeated loop calls. Duplicate timestamps cannot move feedback PWM.

A fresh NaN, infinity, or negative RPM is invalid immediately. Before any valid
sample, after invalid data, or when sample age exceeds 12000 ms, return current
bounded fallback and clear runtime history. At exactly 12000 ms the last sample
is still usable. Missing feedback is never replaced with a fictitious zero RPM.
The first valid new sample restores normal status and anchors at current fallback;
a new sample after an excessive gap also reanchors instead of catching up.

`freeze` holds the internal pre-override PWM while valid samples update timing,
error, and feedforward history. No integral correction accumulates. When released,
only the next sample's bounded correction is applied. Freeze does not mask invalid
or stale feedback, explicit stop, disabled mode, or changed hard bounds. Apply
boost/thermal override outputs outside this controller; do not feed those outputs
back as a continuously changing manual fallback.

## Control law and tuning

The implementation is an incremental PI controller with optional feedforward:

    error = target - measured RPM, replaced by zero inside the dead band
    requested = last_applied_PWM + change_in_feedforward
                + 0.01 * change_in_error + 0.005 * error * dt_seconds

The dead band is inclusive and is `max(20 RPM, 2% of target)`. Feedback `dt` is
capped at four seconds. Normal PWM movement is limited to two percentage points
per second of accepted sample time (at most eight per normal tach update).

The stored controller output is the actually bounded, slew-limited PWM, not an
unbounded integral. This applied-output tracking discards blocked corrections at
both saturation and slew limits. Unreachable targets therefore do not accumulate
integral debt. Frozen updates discard all corrections while tracking error and
feedforward, avoiding a delayed release of their accumulated changes.

Stop, manual mode, fallback transitions, and changed hard bounds intentionally
have priority over slew limiting. Changing a target is otherwise sample-gated
and slew-limited. Changes inside the dead band can still have a bounded transient
from the proportional difference or calibration feedforward.

Gains, dead band, timeout, sample-time cap, and slew rate are fixed in the header,
not additional required API arguments. These are conservative experimental
settings, not proven device tuning. Validate each actual fan's response, tach
noise, minimum sustainable PWM, achievable RPM range, and operating conditions
before integrating. Lower integral gain for oscillation; higher gain trades more
aggressive correction for stability margin. Do not use fast-math options that
assume NaN/infinity cannot occur.

## Optional calibration

`struct RpmCalibrationPoint { float pwm; float rpm; };`

`bool Rpm::set_calibration(const RpmCalibrationPoint *points, std::size_t count);`

Configure between control runs, before enabling. The controller copies 2..16
points into instance-local storage. Both PWM and RPM must be finite and strictly
increasing; PWM must be 0..100 and RPM nonnegative. Duplicate axes, descending
points, out-of-range PWM, null nonempty input, or unsupported lengths are rejected
atomically, preserving the previous table. Passing count zero clears the table
and accepts a null pointer. No allocation or caller-buffer lifetime requirement
is introduced.

The table maps target RPM to PWM by piecewise linear interpolation, clamped to
its endpoints without extrapolation. Its changes provide feedforward on target
changes. Entry still starts at fallback: the initial feedforward is balanced by
a bumpless controller offset, so installing a table does not jump to its absolute
PWM or bypass feedback/slew limits. Blocked feedforward changes are discarded just
like blocked PI corrections; feedback then removes remaining error. Disabled,
stop, and tach-loss runtime resets preserve configuration; explicit `reset()`
clears it. Reconfigure only between runs to avoid calibration-change transients.

No hardware curve is supplied. All table values and plant slopes in the tests
are synthetic fixtures, not measurements or recommended fan settings.

## Host verification

From the repository root, the tested Git Bash command is:

    python -m ziglang c++ -std=c++17 -Wall -Wextra -Werror -pedantic -fno-exceptions -fno-rtti experimental/fan-control/tests/rpm_test.cpp -o ../yuaxi-rpm-sol.exe
    '../yuaxi-rpm-sol.exe'

Tests exercise manual/automatic transitions, reset, explicit stop, defaults and
custom/reversed/equal/nonfinite bounds, dead band, slew, sample timing, duplicate
timestamps, timeout boundaries, invalid telemetry/target/fallback, recovery,
freeze, channel isolation, rollover, calibration validation/copy/interpolation,
and synthetic first-order plants with three slopes. Plant tests check convergence,
prolonged freeze, upper saturation at unreachable targets, and prompt release
from saturation; lower saturation is tested separately. Assertions must stay enabled.
An additional optimized build passed with `-O2 -UNDEBUG`. This Zig toolchain's
`-O2` alone disables assertions; use `-UNDEBUG` when optimizing these tests.

Limitations: no ESPHome build, ESP32 timing validation, device/HA connection,
hardware calibration, GPIO test, or deployment was performed. No RPM controller
can guarantee cooling on absent or misleading tach data; fallback is the supplied
manual command, not an independent thermal failsafe. Stall/boost/thermal policy,
operator OFF, sensor scheduling, override precedence, and final hardware output
remain the integrating supervisor's responsibility.