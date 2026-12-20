# Pure per-channel stall detector

`../stall.h` is a self-contained, header-only C++17 component in namespace
`yuaxi`. It uses fixed-size instance state, no heap, exceptions, GPIO, hardware
I/O, scheduler or wall-clock sleep. Instantiate one `Stall` per fan and serialize
calls for each instance. No other fan-control header is required.

## Public contract

The result aggregate has fields in this exact order:
`StallResult { bool stalled; bool missing; bool recovered; }`.

The public methods are `void reset()` and
`StallResult tick(uint32_t now, bool enabled, float demand, float rpm,
bool fresh, float floor = 15.0f)`.

`now` is monotonic milliseconds represented modulo uint32_t. Unsigned elapsed
subtraction supports clock rollover; an already completed startup grace never
restarts merely because the clock wraps. Call regularly: do not leave an
unobserved interval of a full uint32_t clock period. Backward clock corrections
are unsupported; reset when changing clock domains.

`demand` is the steady pre-boost effective PWM percentage, not the temporary
boost output. Detect only while enabled, demand is finite and positive, and
demand >= floor. Disabling, intentional zero, negative/nonfinite demand, or
dropping below floor clears all state and returns all false, without a recovery
pulse. Re-entry starts a new startup grace. Call `reset()` for explicit operator
OFF even if another layer would otherwise substitute a nonzero safety demand.
Positive out-of-range demand is treated as eligible (callers should supply
0..100). Floor clamps to 0..100; a nonfinite floor uses 15. Zero demand remains
off even with floor zero.

`fresh` must identify a newly acquired tach sample, normally once per 4000 ms.
A fresh sample with the same timestamp as the previously consumed fresh sample
is ignored. Repeated ticks with `fresh=false` never count RPM evidence. A
`fresh=false` call followed by `fresh=true` at the same timestamp can consume the
new sample. The interface cannot distinguish cached data incorrectly marked
fresh at different timestamps: callers must deassert fresh after consumption.
RPM is valid only if finite and nonnegative; negative, NaN and infinities are
missing telemetry, not zero speed.

## Detection and tuning

Current constants are private compile-time policy, not additional required API
arguments:

| Policy | Value | Boundary |
| --- | --- | --- |
| Startup grace | 8000 ms | Samples at elapsed >= 8000 ms count |
| Near-zero RPM | 60 RPM | RPM <= 60 counts toward stall |
| Stall confirmation | 3 samples | Consecutive valid, eligible lows |
| Recovery threshold | 120 RPM | RPM >= 120 counts toward recovery |
| Recovery confirmation | 2 samples | Consecutive valid highs while stalled |
| Missing/stale timeout | 12000 ms | Age >= 12000 ms is stale |

With samples at 0, 4000, 8000, 12000 and 16000 ms, continuously zero speed
latches at 16000 ms. Startup samples are not banked. A reading above 60 breaks
the low sequence. Once latched, a reading below 120 breaks the high sequence,
but does not clear the stall. Thus readings in the deadband cannot confirm
recovery. `recovered` is true only on the tick consuming the second qualifying
high; it is not a persistent status or emitted on reset/disable/off.

An invalid fresh reading flags `missing` immediately, including during startup.
Without any valid sample, timeout runs from eligibility entry; otherwise it runs
from the last valid fresh sample. Missing clears on the next valid fresh sample.
An invalid reading or a stale gap breaks both partial evidence sequences but
preserves any latched stall. Gaps are checked before consuming a returning
sample, even without intervening ticks. A missing sample is never synthesized
as zero; a latched stall and missing may both be true. Time passage only has an
effect when `tick` is called (except explicit `reset`).

Tune thresholds against the slowest legitimate fan speed and actual tach
sample interval. Keep the recovery RPM above the near-zero RPM, allow enough
startup time for a loaded fan, and leave margin above the normal sample period
before declaring stale. Timing is sample-based: changing the tach interval
changes detection latency. Changes to private constants require matching test
updates. These defaults are conservative starting policy, not fan calibration.

## Tests

From the repository root in the supplied Git Bash environment:

```sh
python -m ziglang c++ -std=c++17 -Wall -Wextra -Werror -fno-exceptions -fno-rtti experimental/fan-control/tests/stall_test.cpp -o ../yuaxi_stall_sol_test.exe
'../yuaxi_stall_sol_test.exe'
```

Tests cover grace boundaries, low/recovery hysteresis, duplicate ticks, disabled
and off paths, default/custom/clamped floors, invalid telemetry, stale gaps,
reset, independent channels, uint32_t rollover and a channel active through a
complete clock cycle. The test includes the header first to check its
self-contained includes. Tests use explicit checks rather than `assert`, so
optimized builds retain all checks.

## Limitations

Host-only verification; no ESPHome 2026.6.5, ESP32 dual-core, DS18B20, actual
fan, tach wiring or Home Assistant integration was exercised. This component
does not implement temperature protection, boosts, retry budgets, RPM control,
or distinguish a mechanically blocked fan from a tach source sending valid
zero readings. It does not infer a minimum physical time between fresh samples;
the caller owns sample identity and acquisition cadence. Instances have no
shared mutable state but individual instances are not thread-safe. Use one
serialized owner per channel; do not call the same instance concurrently from
both cores. Compile without fast-math assumptions that discard nonfinite checks.