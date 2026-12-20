# Bounded startup and stall kicks

`boost.h` is an independent, header-only C++17 state machine in namespace
`yuaxi`. Use one `Boost` instance per fan channel. It allocates no heap memory,
throws no exceptions, and performs no GPIO, tach, temperature, timer, or other
hardware I/O. It has no dependency on other control headers or ESPHome APIs.
The intended integration is ESPHome 2026.6.5 English V2 dual-core DS18B20;
host tests do not establish firmware or hardware compatibility.

## Public contract

The result is an aggregate with exactly this field order:

    struct BoostResult { float pwm; bool boosting; bool exhausted; unsigned attempts; };

The public methods are:

    void reset();
    BoostResult tick(uint32_t now, bool enabled, float demand, bool stalled,
                     float strength = 100.0f, uint32_t duration_ms = 1500);

A default-constructed instance is reset. `reset()` clears every state field,
including startup, cooldown, retry count, and recovery timing. No background
work or wall-clock sleeps occur: only calls to `tick()` advance the controller
(other than explicit `reset()`).

- `now`: monotonic milliseconds modulo 2^32. Elapsed time uses unsigned
  subtraction, including across timestamp rollover. Keep consecutive calls
  less than 2^31 ms apart; full wraps or backward time cannot be distinguished.
- `enabled`: enables this boost feature, not the physical fan. When false,
  immediately cancel any kick, reset all state, and return sanitized demand.
  Explicit operator OFF must pass demand zero (and reset other controllers).
- `demand`: latest steady, pre-boost effective PWM percentage. Finite values
  clamp to 0..100. Zero or negative demand immediately cancels and resets;
  nonfinite demand is invalid and takes the same zero/reset path. Do not feed
  this controller's boosted output back as its own demand.
- `stalled`: upstream latched, confirmed stall indication. This controller
  receives no RPM or freshness signal and must not interpret missing tach as
  zero. Do not turn a missing/unknown sample into a false recovery indication.
- `strength`: finite values clamp to 0..100; NaN and infinities use 100.
  During a kick, PWM is max(latest sanitized demand, captured strength), so a
  kick never lowers demand, even if demand rises during the kick.
- `duration_ms`: unsigned duration clamped to 0..10000 ms. Zero disables new
  kicks without consuming stall attempts. A skipped startup is not deferred:
  later enabling a nonzero duration permits stall retries, not a new startup.
  Duration and strength are captured when each kick starts. Parameter changes
  do not extend, shorten, or modify an in-progress kick; OFF/disable/reset can
  always cancel it immediately.

## State and bounded retry behavior

1. The first enabled positive-demand tick starts one startup kick. Startup is
   separate from stall attempts, even when `stalled` is already true.
2. A kick ends on the first tick with elapsed time >= captured duration. That
   tick returns the latest nonboost demand and starts an 8000 ms cooldown.
   Cooldown starts at the observed end, not at the theoretical deadline: a
   delayed tick must not skip the actual unboosted observation interval.
3. After cooldown, if stalled and duration is nonzero, start a stall retry and
   increment `attempts`. There are at most two retries per fault. A later stall
   after a healthy startup can start immediately if cooldown already elapsed.
4. After the second retry finishes, `exhausted` is true. No further kicks occur
   until recovery or reset. Changing `stalled` every tick does not rearm it.
5. Recovery requires at least 12000 ms of continuously observed `stalled=false`
   outside kicks. Any stalled tick or active kick breaks that recovery window.
   Recovery clears the retry budget and exhaustion but does not rearm startup.
   OFF, disable, and explicit reset clear everything and do rearm startup.

`boosting` means a kick interval is active, even when strength <= demand and
PWM is unchanged. `attempts` is the number of stall retries started since reset
or sustained recovery (0..2), excluding startup. `exhausted` becomes true once
the second retry has ended, not while that last permitted retry is active.
Neither demand changes nor momentary false stall indications replenish attempts.

## Tuning and integration limitations

The default is 100% for 1500 ms. Tune strength and duration against the actual
fan's start requirements; 10000 ms is a hard software ceiling, not a thermal or
electrical safety certification. Zero duration is an explicit no-kick setting.
The fixed 8000 ms cooldown allows two nominal 4000 ms tach periods at steady
nonboost demand. The fixed 12000 ms recovery window spans three nominal tach
periods. These elapsed windows cannot prove that fresh samples arrived: the
upstream stall detector must supply valid, latched recovery semantics and handle
stale/nonfinite tach telemetry itself.

Call tick regularly, evaluate tach/stall state before calling it, and promptly
apply the returned PWM. A stopped scheduler can leave the previously applied
hardware output active beyond the configured duration; the pure controller has
no autonomous timer or watchdog. Continued false stall input between calls is
assumed; unseen toggles cannot be detected. There is no persistent fault storage
across reboot and no automatic shutdown when retries exhaust: nonboost demand
continues. Coordinate thermal protection and explicit OFF in the integrator.
Do not let repeated feature toggling or resets unintentionally bypass retry
limits. Serialize calls per instance across ESP32 cores; the class is not
thread-safe. Independent instances share no mutable state.

## Host tests

From the repository root in the provided Windows Git Bash environment:

    python -m ziglang c++ -std=c++17 -Wall -Wextra -Werror -pedantic -fno-exceptions -fno-rtti experimental/fan-control/tests/boost_test.cpp -o ../yuaxi_boost_sol_20261220.exe
    ../yuaxi_boost_sol_20261220.exe

Tests use only the standard library and include `../boost.h` first, exercising
header self-containment. Coverage includes startup, exact deadlines, bounded
retries, cooldown, exhaustion under rapidly toggling stall input, sustained
recovery, immediate OFF/disable/reset, finite and nonfinite limits, zero/maximum
and captured durations, latest-demand restoration, late ticks, timestamp
rollover for kick/cooldown/recovery, and independent channel instances.
No hardware, Home Assistant, secrets, or firmware deployment is used.