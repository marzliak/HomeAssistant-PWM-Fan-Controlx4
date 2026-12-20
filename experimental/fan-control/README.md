# Experimental Fan Control supervisor

Additive, opt-in integration for the checked-in English V2 dual-core DS18B20
configuration and ESPHome 2026.6.5. Nothing here edits or installs upstream
firmware. This is not a flashed or hardware-qualified release.

## Files and ownership

- `supervisor.h`: portable, header-only C++17 arbitration in namespace `yuaxi`.
  One instance per channel; no allocation, exceptions, hardware calls or sleeps.
- `generate.py`: derives standalone YAML from
  `firmware/en/v2.0/dual-core/ds18b20/config.yaml` at generation time, replaces
  credential fields with `!secret` references, and copies the five headers.
- `supervisor_test.cpp`: tests the integration against the four real algorithms.
- `integration_test.py`: topology, credential-reference and generation guards.
- `wiring_test.py`: compiles and executes the actual generated control lambdas
  against a deliberately small host I/O facade and the real algorithms.
- `verify.py`: repeatable host tests, real ESPHome validation and source generation.

The independent `stall.h`, `boost.h`, `thermal.h`, `rpm.h`, their tests and their
documentation belong to the feature implementations; this integration does not
modify them. Generation stops if any required header is missing. Generated YAML,
credentials, executable tests and ESPHome build directories belong outside git.

## What is preserved

The generator derives rather than copies the upstream configuration. It retains
all factory entity names, four source selectors and curve parameters, the four
5-second temperature curves, temperature/RPM sampling intervals, tach filters,
Bluetooth proxy, captive portal, factory-reset button, web server, encrypted API
and ESPHome OTA support. Pin assignments remain:

| Channel | PWM | Power switch | Tach |
| --- | --- | --- | --- |
| 1 | GPIO16 | GPIO21 | GPIO32 |
| 2 | GPIO17 | GPIO22 | GPIO33 |
| 3 | GPIO18 | GPIO23 | GPIO25 |
| 4 | GPIO19 | GPIO13 | GPIO26 |

The DS18B20 bus remains GPIO14. PWM remains 25 kHz. Power switches remain internal
and ALWAYS_OFF at initialization. The upstream FanCall 1..100 speed clamp is
preserved even where curve rounding yields zero just above the cutoff. At or
below T-Min, the curve still switches power completely off. Invalid temperature
holds the preceding curve command; all nonfinite values, not just NaN, are
invalid in this integration. Curve interpolation, rounding and upper limit are
otherwise taken from upstream.

With opt-ins disabled, physical manual/curve operation is unchanged except for
the explicit-OFF safety behavior and command/feedback separation described below.
A change back to Unbound restores the last operator PWM, not a controller-written
speed. Upstream topology changes require reviewing the generator; basic topology
guards fail rather than silently leaving a second output owner.

## HA controls and diagnostics

Each channel adds four real template switches, all ALWAYS_OFF after boot:

- Fan N Stall Detection
- Fan N Kick Boost
- Fan N Thermal Failsafe
- Fan N RPM Control

Enable Stall Detection as well as Kick Boost for stall retries. Boost alone
provides the startup kick. Thermal Failsafe is effective only with a bound source.
RPM Control is effective only with an Unbound source; a bound curve wins and
reports Mode Conflict instead of two controllers fighting.

Each channel also exposes restored configuration numbers:

- RPM Target: 0..20000 RPM, step 10, initially 0 (stop in active RPM mode).
- Thermal Safe Floor: 0..100%, initially 100%.
- Boost Strength: 0..100%, initially 100%; never lowers current demand.
- Boost Duration: 0..10000 ms, step 100, initially 1500; zero disables kick pulses.

Diagnostics per channel: Stalled, Tach Missing, Kick Attempts Exhausted, Thermal
Fault, RPM Limited, Boost Active, Mode Conflict, Applied PWM and Kick Attempts.
RPM Limited includes slew limiting as well as saturation; it holds the latest
real control-sample result between tach samples. Tach Missing is meaningful when
stall detection or RPM control is enabled, not an unconditional tach alarm.

The existing Fan N entity is intentionally a command interface, not measured or
applied output feedback. It keeps the operator's on/off and speed request;
automatic curves, kicks, failsafe and PI never write back into that entity.
Applied PWM and physical RPM are the feedback entities. Thus a boot-started curve
can run while Fan N still shows its initial OFF command state. Sending OFF again
is honored: ESPHome 2026.6.5 publishes state callbacks even for redundant commands.
This distinction avoids both feedback loops and controller writes clobbering the
manual request. Dashboards must use Applied PWM/RPM to show actual operation.

## Arbitration and stopping

Priority, highest first:

1. Explicit operator OFF. The command callback latches stop, clears manual/curve
   demand and invokes the one output-owner script immediately. Every stopped
   tick resets all four algorithms. Only an explicit ON command releases stop;
   changing a feature switch, target, temperature or source cannot release it.
2. Active Unbound RPM mode with target zero: stop and reset PI/kicks. Raising the
   target is an intentional restart request unless operator OFF remains latched.
3. Bound thermal failsafe fault: raise output to at least the safe floor, never
   lower the normal demand. Kicks are suppressed during a thermal fault.
4. Valid curve cutoff (zero curve demand, no thermal fault): power off, cancel
   kick/retry state and clear stall evidence; RPM cannot override a bound cutoff.
5. Bound temperature curve, or Unbound manual PWM / opt-in RPM controller.
6. Startup/stall boost can only raise the selected steady command. It freezes PI
   on that same tick; boosted tach samples cannot wind up the controller.

Each channel has one supervisor and one serialized ESPHome script owns both its
physical PWM and power switch. The factory speed fan uses a no-op template output
as a demand sink. No automation writes physical outputs elsewhere. Manual demand
and curve demand have separate storage. A manual speed change while bound takes
effect immediately, then the next normal 5-second curve evaluation takes over,
as in the factory behavior.

The stop latch is runtime state, not a persistent emergency stop across a power
cycle. Boot retains the factory restore/automatic-curve startup policy; opt-in
switches return OFF. Use an external power interlock if a persistent safety stop
is required. This software does not claim a safety-rated stop.

## Sampling, time and recovery

The output-owner script ticks every 100 ms; operator commands and curve updates
also invoke it. No wall sleeps implement control behavior. All algorithm times
are unsigned 32-bit monotonic milliseconds; rollover is exercised in host tests.
The ESPHome adapter runs on its serialized automation loop, not a new task.

Tach `on_value` marks an actual post-filter sample, consumed once on the next
supervisor tick. Temperature `on_value` increments a source sequence; every
channel independently consumes the sequence of its selected source. Re-reading
cached telemetry every 100 ms or publishing diagnostics every second never
creates a fresh sample. Multiple events between ticks coalesce to the latest
sample; the expected periods are 4 seconds for tach and 5 seconds for temperature.
Changing the bound source resets that channel's algorithms and waits for a new
sample from the newly selected source instead of accepting its cached reading.

The underlying policies remain those of the four real headers:

- Stall: 8-second startup grace, three fresh RPM samples at or below 60 to latch,
  two at or above 120 to recover, 12-second stale timeout; missing is not zero.
- Boost: startup separate from at most two stall retries, 8-second cooldown,
  12-second stable nonstalled recovery before retry-budget rearm. Pulse duration
  is bounded at 10 seconds. Output returns to the latest nonboost command.
- Thermal: 15-second invalid/stale grace, DS18B20 range/power-on/slew checks,
  three valid spaced samples spanning at least 10 seconds, then gradual floor
  release at 5 percentage points/second. Fault remains set through recovery.
- RPM: fresh-sample control, bounded slew and anti-windup, manual fallback for
  missing/invalid telemetry. The integration does not configure calibration.

Source or mode changes are explicit configuration actions, not stall recovery.
Repeatedly changing bindings can reset controller/retry state; do not automate
binding toggles as a retry strategy. Diagnostics are not a rotor safety proof.

## Reproduce verification

From the repository root, run the following single command. It creates a unique
`sol-esptest-*` directory in the temporary directory and never overwrites
an existing `secrets.yaml`:

    python -B experimental/fan-control/verify.py

Optionally append `--output ../sol-esptest-new`
with a new directory name. The runner requires ESPHome 2026.6.5 on PATH and the Python `ziglang==0.14.1` package
(override with `ESPHOME_BIN` and `ZIG_PYTHON` for separate environments); it installs nothing. It runs:

1. Five C++ host executables (the four feature suites plus the supervisor), built
   with C++17, `-Wall -Wextra -Werror -fno-exceptions` and no nonstandard C++ libs.
2. Three Python generator tests and four groups of generated-wiring host checks.
3. Real `esphome config`, with output captured to `validation.log`.
4. Real `esphome compile --only-generate`, with output captured to `generate.log`.
5. Checks for the real ESPHome success markers, generated `build/src/main.cpp`
   and exact copies of all five headers in `build/src`.

The runner uses only dummy credentials it explicitly creates in the new output
directory. It prints status, not expanded YAML or keys. Dummy secrets are visibly
marked NOT-FOR-DEPLOYMENT. Do not deploy these artifacts. Logs remain outside git.

To generate an example without creating or reading a secrets file:

    python -B experimental/fan-control/generate.py --output ../sol-fan-example

The resulting `fan-control.yaml` contains `!secret` references for `device_name`,
`device_friendly_name`, `api_encryption_key`, `ota_password`, `wifi_ssid`,
`wifi_password`, `fallback_ssid` and `fallback_password`. Provision a separate
private secrets file outside git through your normal secure process; API and OTA
credentials must be distinct per experimental device, not copied from the factory
source. No real credential generation or secret-store access is performed here.
The generated device name retains the MAC suffix policy. Existing installed
configuration and existing device identities are never changed by generation.

`--dummy-secrets` is exclusively for offline validation in a new directory.
The generator refuses output inside the repository and refuses to overwrite a
secrets file when that flag is used. Normal generation copies only the required
headers and writes YAML; it does not touch an existing secrets file.

## Verified outcomes and limitations

The complete runner has produced these results on this host with ESPHome 2026.6.5:

- Stall: `PASS: 166 checks`.
- Boost: `PASS: 79550 checks`.
- Thermal: `thermal: 36611 checks passed`.
- RPM: synthetic slopes 20, 35 and 50 convergence/freeze/saturation checks passed;
  `rpm tests passed`.
- Six supervisor scenario groups passed, including bounded real-header retries,
  explicit stop, curve/RPM conflict, thermal override and rollover.
- Three generator tests and four generated-wiring scenario groups passed.
- ESPHome: `Configuration is valid!` and `Successfully generated source code.`

Source generation is not target compilation: no ESP-IDF link, firmware size,
flash partition fit, target C++ compilation, hardware timing, fan calibration,
physical stall/recovery, OTA transfer or HA entity registration has been tested.
The host facade tests the generated lambda bodies, not ESPHome's hardware drivers
or runtime scheduling. The inherited web server/captive portal security posture
is unchanged; keep the example on a trusted isolated network. No full PlatformIO
download/build, device/HA connection, flashing, deployment or publication is part
of verification. These limitations must be resolved under a separately approved
hardware/deployment plan before real use.