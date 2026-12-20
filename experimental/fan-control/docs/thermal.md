# Bound DS18B20 thermal guard

`../thermal.h` is a self-contained, header-only C++17 component in namespace
`yuaxi`, intended for the ESPHome 2026.6.5 English V2 dual-core DS18B20 target.
It has no ESPHome dependencies, allocation, exceptions, GPIO or hardware I/O.
Create one `Thermal` instance per fan channel. All state is per instance. No
background task, wall-clock timer or sleep is used; time advances only on `tick`.
`reset()` explicitly clears every state field and sample-history baseline.

## Public contract

The mandatory result is an aggregate in this exact field order:

```cpp
struct ThermalResult { float pwm; bool fault; };
class Thermal {
public:
    void reset();
    ThermalResult tick(uint32_t now, bool enabled, bool bound, float temp,
                       bool fresh, float demand, float safe_floor = 100.0f);
};
```

- `now`: monotonic unsigned 32-bit milliseconds, allowing normal rollover.
  Call chronologically and regularly; no backward clock adjustment or gaps of
  half the uint32 range or longer. Call `reset()` before starting a new epoch.
- `enabled=false`: explicit operator OFF/bypass. Reset and pass demand through.
  The caller supplies zero demand if OFF must produce zero PWM.
- `bound=false`: no configured temperature probe. Reset and pass demand through;
  an unbound probe is not a failed bound probe.
- `temp`: degrees Celsius. Only inspect it when `fresh=true`.
- `fresh=true`: one newly delivered temperature sample, normally every 5 seconds,
  even when its numeric value is identical to the previous sample. Pulse this
  flag once per callback/sample, not on every control-loop iteration.
- `demand`: latest pre-guard requested PWM, in percent. Zero with enabled/bound
  still means thermal-curve cutoff, NOT operator OFF; sensor failure overrides
  it. The class does not implement a temperature curve or overtemperature trip.
- `safe_floor`: minimum PWM while faulted, default 100%. The returned PWM never
  lowers a higher demand. Finite percentage inputs clamp to [0,100]; nonfinite
  demand or floor normalizes conservatively to 100%, including during bypass.
- `fault`: latched failure, including recovery confirmation and gradual release.
  It can remain true while high demand masks the guard's additional PWM.

## Detection and timing

Accepted fresh temperatures must be finite and within [-55,125] C inclusive,
except exactly 85 C. That exact DS18B20 power-on sentinel is rejected
conservatively; -127 C disconnect values are already outside the allowed range.
Neighboring representable readings around 85 C are not rejected as sentinels.

After the first accepted sample, a fresh change is also rejected if its absolute
magnitude exceeds `10 C + 5 C/s * elapsed_since_last_accepted_sample`. This is a
symmetric jump plausibility check, not a physical thermal model. Rejected samples
do not replace the accepted baseline or refresh its timestamp. The allowance
grows with elapsed time, so a stable new plausible temperature is not permanently
locked out by a single jump. The first accepted sample has no jump baseline.

The first enabled/bound tick starts a 15,000 ms startup grace period, during which
demand passes through. Every accepted fresh sample refreshes this age anchor.
At age >=15,000 ms without an accepted sample, latch a fault and apply the floor.
Thus invalid/disconnected readings and silent/stale updates share one timeout;
invalid callbacks never restart grace. Grace is measured from the last accepted
sample, not from the first bad callback. A valid transient sample before the
deadline cancels the pending failure. Repeated identical fresh valid samples
continually refresh the anchor and cannot cause a stale-value fault.

Age is checked BEFORE processing the current sample. A late fresh valid sample
at or after the deadline cannot erase an outage: it can only start recovery.
The fault becomes observable on the first tick at/after the deadline, never in
between ticks. Temperature values accompanying `fresh=false`, even NaN, are not
new evidence and cannot refresh freshness or invalidate a previously good sample.

## Recovery and gradual release

A fault requires at least three accepted fresh samples spanning at least
10,000 ms. Counted samples must be separated by at least 1,000 ms. Repeated
calls at the same time cannot recover. Every accepted sample still refreshes
freshness, even if it is too close to count toward confirmation. An invalid fresh
sample or a new stale timeout resets confirmation. Identical fresh temperatures
are valid recovery evidence.

Through confirmation, return `max(demand, safe_floor)` with `fault=true`.
The confirming sample starts release at the full configured floor; it does not
consume earlier elapsed time as release credit. On subsequent ticks the guard's
floor declines by 5 percentage points per elapsed second. Always return the
maximum of this releasing floor and the latest demand. Requested increases take
effect immediately, and the latest demand (not a cached old PWM) wins after
release. A temporarily higher demand does not prematurely discard a lower
release envelope: clear the fault only when the floor has reached both current
demand and the demand captured at confirmation. This avoids a speed step if a
briefly higher demand falls again during release.

Fresh invalid telemetry during release immediately cancels release, restores the
configured safe floor and restarts confirmation. A stale timeout does the same.
An increase of `safe_floor` during release raises the envelope immediately to at
least the new floor and skips the downward step on that tick. A decrease does
not accelerate release; downward movement remains rate-limited. While waiting
for confirmation rather than releasing, floor changes apply immediately.
Disable, unbind or explicit `reset()` always discard the fault, recovery and ramp.

## Tuning

The interface intentionally has no additional required arguments. The private
constants in the header are the source-level tuning points:

| Setting | Default | Rationale |
| --- | --- | --- |
| `kGraceMs` | 15000 ms | Three nominal 5-second temperature intervals |
| `kRecoveryMs` | 10000 ms | Three normal fresh samples across two intervals |
| `kRecoverySpacingMs` | 1000 ms | Reject burst calls as independent confirmation |
| `kReleasePerSecond` | 5 PWM percentage points/s | Gradual return after confirmation |
| Jump allowance in `valid_temperature` | 10 C + 5 C/s | Broad allowance with rejection of abrupt corruption |

Keep the timeout longer than expected sample cadence plus scheduler jitter.
Choose a floor sufficient for the actual fans; a low or zero configured floor
weakens protection by design. Review physical temperature range, sentinel policy,
jump allowance and release rate for the installation before integrating.
Do not compile with fast-math/finite-math-only assumptions: nonfinite telemetry
checks are part of the protection contract.

## Host verification

From the repository root in Git Bash:

```sh
python -m ziglang c++ -std=c++17 -Wall -Wextra -Werror -pedantic -fno-exceptions -fno-rtti experimental/fan-control/tests/thermal_test.cpp -o ../yuaxi-thermal-sol.exe
'../yuaxi-thermal-sol.exe'
```

The independent test includes `../thermal.h` first, verifying header
self-containment, and checks the aggregate result contract. Tests cover bypass,
zero demand, range endpoints, sentinels, nonfinite inputs, clamping, grace and
stale boundaries, identical samples, implausible jumps, recovery confirmation,
burst rejection, interrupted recovery, gradual release, latest/higher demand,
floor changes, explicit reset, channel isolation and uint32 rollover during both
grace and recovery/release. A deterministic 12,000-tick sequence additionally
checks finite bounded outputs, no reduction of demand, and bypass invariants.
Tests do not use sleeps, devices, credentials, HA or other agents' components.

## Limitations

- Host compilation and tests only; no ESPHome firmware build, ESP32 execution,
  device test, electrical validation or deployment is claimed.
- Exactly 85 C can also be a genuine temperature; rejecting it is deliberately
  conservative and may force a safe fault at that actual temperature.
- Fresh-but-stuck plausible numeric readings cannot be distinguished from a
  genuinely stable temperature with this interface. Upstream must report real
  conversion freshness, disconnected/nonfinite values and probe binding honestly.
- A sudden genuine temperature change may fail the jump heuristic. The eventual
  safe fault is conservative, but this component is not an independent high-limit
  thermostat and can pass demand during grace. Use a separate overtemperature
  policy and appropriate hardware protection where required.
- No probe identity, CRC, bus health, sensor power-cycle or redundant-sensor
  diagnosis is available. There is no way to know that a configured probe was
  swapped unless the caller resets/rebinds the channel explicitly.
- Call from one serialized context per instance. This class is not thread-safe;
  a dual-core caller must serialize sensor callbacks and control ticks externally.
- Output does not prove fan rotation or cooling effectiveness. Stall, RPM and
  boost coordination, PWM arbitration and hardware I/O are outside this module.