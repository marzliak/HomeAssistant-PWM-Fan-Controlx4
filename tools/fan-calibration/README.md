# Automatic fan calibration CLI

English-only, Python standard library, no installation or firmware changes. Python 3.10+ is required; the offline suite has been exercised with Python 3.14 on Windows. Run commands below from the repository root. Use `python` instead of `python3` if that is your Python executable.

## Offline quick start

```text
python3 -B tools/fan-calibration/fan_calibration.py --help
python3 -B -m unittest discover -s tools/fan-calibration -v
python3 -B tools/fan-calibration/fan_calibration.py --simulate --output tools/fan-calibration/runs/my-simulation
```

The output directory must not already exist. Without `--output`, the tool creates a uniquely named directory inside `tools/fan-calibration/runs/`. Without either `--simulate` or `--target`, it only prints help and does not connect anywhere.

Simulation is explicitly synthetic, deterministic, uses virtual time, and opens no network connections. Its fan starts from rest at 35%, sustains rotation down to 20%, and starts at ON/60%. The default recommendation is 45% (35% plus a 10-percentage-point margin). These are simulation results, not measurements of any physical fan. Both the final ON/OFF state and retained percentage are restored. Tests block socket creation, and report tests use temporary directories inside this tool directory.

## Safety contract

Real targets are GET-only by default. Calibration requires ALL of:

- `--actuate`: authorize real fan commands and automatic restoration.
- `--allow-stop`: explicitly authorize repeated power cuts, stalls, and starts. Restoration of an initially OFF fan may temporarily turn it ON to restore its retained percentage.
- `--channel 1`, `2`, `3`, or `4`: explicitly identify the physical output.
- `--expect-ip`: the independently verified, exact IP Address text; it must match the target's literal IP.
- `--expect-version`: the independently verified, exact ESPHome Version text.

Only unauthenticated `http://literal-IP[:port]` origins are supported. No DNS hostnames, URL credentials, authentication, proxies, TLS, paths, redirects, or write retries are supported. No HA or native API calls are made. No firmware, temperature bindings, parameters, or recommended settings are changed.

The IP Address and ESPHome Version telemetry are checked repeatedly, including before commands and restoration. Entity IDs, ON/OFF state, percentage, temperature source, and RPM are validated. A finite numeric RPM in 0..100000 is required; booleans, numeric strings, missing values, NaN, infinity, and negative RPM are refused. The selected temperature source must remain `Unbound`. Missing/invalid source telemetry is also a refusal, not permission. The tool never unbinds a temperature source for you.

IMPORTANT: The documented HTTP API exposes no unique authenticated hardware identity. IP plus firmware-version text is a consistency check, not a serial-number or MAC check and not protection against spoofing, duplicate devices, or IP reassignment with identical firmware. Independently verify the physical controller and channel before consenting. If unique hardware identity is mandatory, do not use real actuation with this API.

Use only on a supervised, noncritical test setup with independent cooling. Resolve competing HA schedules, other clients, and all automation yourself before running. This tool neither accesses nor changes HA. It is not a thermal safety controller and does not monitor temperatures or shut down protected equipment.

## Read-only inspection

The following address is reserved documentation data, not a real device:

```text
python3 -B tools/fan-calibration/fan_calibration.py --target http://192.0.2.10 --channel 1
```

This performs only GET requests and prints identity, fan state/percentage, temperature-source binding, and RPM as JSON. Bound temperature control can be inspected but cannot be calibrated. Read-only inspection does not create calibration reports. `--expect-ip` and `--expect-version` may also be supplied to check an inspection against independently verified values.

## Real actuation template — do not run without physical verification

Replace every documentation value yourself. The version string below is a placeholder, not a detected version. This template was NOT executed against hardware:

```text
python3 -B tools/fan-calibration/fan_calibration.py --target http://192.0.2.10 --channel 1 --expect-ip 192.0.2.10 --expect-version "EXACT VERIFIED VERSION TEXT" --actuate --allow-stop --output tools/fan-calibration/runs/physical-test
```

Permissions are command-line flags, not an interactive prompt; supplying them constitutes consent. The tool does not silently infer a channel, stop permission, or identity. It refuses calibration when the initial retained speed is zero, since this API only accepts `speed_level=1..100` and cannot restore a retained zero after testing.

## Measurement procedure

1. Validate identity, selected fan state, Unbound source, and initial RPM. Save and flush `initial.json` before the first write. Refuse to proceed if saving fails.
2. Command 100%, then descend through 95%, 90%, and so on in 5-percentage-point intervals to 5%. Zero uses `turn_off`, NEVER `turn_on?speed_level=0`.
3. After each command, confirm the fan state. Settle for at least 8 seconds (default). Then obtain at least 3 RPM samples (default), each after a further wait of at least 5 seconds (default).
4. Report the lowest fully rotating setting in the contiguous descending region starting at 100%. Any zero sample breaks the sustained region. Rotation must be demonstrated at 100%; zero-command samples must all be zero.
5. Separately perform at least 3 independent start-from-rest sweeps. For EVERY candidate (5%, 10%, ... 100%), turn OFF, settle, obtain multiple zero-RPM samples to confirm rest, then try that candidate with settling and multiple RPM samples. The first candidate with all-positive samples is that sweep's start threshold. Even a failed candidate is followed by a fresh power cut and rest confirmation. A successful previous candidate never seeds the next start test.
6. Recommend the larger of the sustained threshold and the worst repeated start threshold, plus `--margin` (default 10 percentage points), capped at 100%. `margin_capped` reports insufficient headroom. Do not treat a capped recommendation as a validated safety margin. No recommendation is applied.
7. Restore the original ON/OFF state AND retained percentage only while ownership and identity checks still pass. Read back and confirm the restored state.

The firmware updates RPM every 4 seconds; 5-second spacing avoids repeatedly reading the same normal update window. The initial 8-second settling period allows two tachometer windows; increase it for a slow fan. The tool checks ownership during waits at intervals no longer than 5 seconds, plus before/after commands and samples. HTTP overhead adds to elapsed time. No reads are retried automatically.

The API has no RPM update sequence or timestamp, so these are time-separated observations, not proof that the firmware published a fresh update. Identical RPM values are valid and are not fabricated into different samples. A frozen but plausible sensor cannot reliably be detected. Full-speed rotation and OFF/rest checks catch some, not all, stale or disconnected tachometer problems. Confirm tachometer wiring and the correct pulses-per-revolution interpretation; the firmware uses a 0.5 multiplier.

Threshold resolution is 5 percentage points, not an exact motor threshold. RPM is tachometer feedback, not measured airflow. A positive RPM alone does not prove stable cooling. Results apply only to the tested fan, supply, load, orientation, temperature, and observation window. Long-term reliability, cold starts, and thermal performance need separate validation.

## Options and timing

| Option | Default | Allowed range |
| --- | --- | --- |
| `--timeout` | 5 s | 0.1..30 s per HTTP request |
| `--settle` | 8 s | 8..300 s |
| `--interval` | 5 s | 5..60 s between RPM reads |
| `--samples` | 3 | 3..20 integer samples per setting |
| `--repeats` | 3 | 3..10 integer start-from-rest sweeps |
| `--margin` | 10 points | 0..50 integer percentage points |

Each HTTP request has a bounded connection timeout and a deadline timer that shuts down the connection if headers/body stall. Responses are limited to 64 KiB. One connection is used at a time, without redirects or retries. A POST response alone never confirms a state change: the calibrator reads back the fan. Hardware support for this strict readback behavior has not been tested.

Real calibration can take many minutes, particularly when start thresholds are high. The finite option ranges and finite sweeps bound the protocol workload; this is not a guarantee of cooling safety for that duration. Use Ctrl+C to request cancellation, not a forced process kill.

## Artifacts

- `initial.json`: durable pre-write snapshot of ON/OFF, retained percentage, channel, options, simulation marker, timestamp, and recovery guidance. Keep it until cooling is independently verified.
- `samples.csv`: UTC observation timestamp, monotonic elapsed seconds, phase (`descending`, `rest`, `start`), trial, commanded percentage, sample index, and RPM. Every row is flushed and synced immediately. For OFF/rest, percentage 0 means power cut, not an applied PWM duty. Simulation timestamps use a fixed virtual epoch.
- `summary.json`: status/error, initial state, restoration result/error, all raw samples, sustained threshold, repeated start thresholds, recommendation/margin, options, and simulation marker. Partial/aborted runs retain observations when report writing is possible.
- `chart.svg`: dependency-free, labeled PWM/RPM scatter chart. Blue is descending, orange is start-from-rest, gray is rest confirmation. Repeated identical samples overlap. Charts from aborted runs are partial evidence, not completed calibrations.

Existing output directories and report files are never overwritten. Ignore recommendations unless the run completed and restoration was confirmed. JSON and charts are written after restoration; disk or process failure can leave them incomplete or absent. The synced initial snapshot and CSV remain the primary crash-recovery evidence. No automatic resume is provided.

## Cancellation, ownership, and recovery

A normal error or Ctrl+C runs a guarded restoration attempt. Initially OFF with a retained nonzero percentage is restored by setting that percentage while ON and then using `turn_off`; both transitions are read back. Restoration is reported as `confirmed`, `not_needed`, `skipped_conflict`, or `failed`.

If fan state/retained percentage, target identity, or thermal ownership changes unexpectedly, the tool stops and does NOT overwrite the conflicting state with the initial state. It emits `RECOVERY REQUIRED` when restoration fails or is skipped after actuation. This is deliberate: another operator's emergency command must win. If telemetry is unavailable, restoration fails closed instead of issuing blind writes. Writes with uncertain outcomes are not retried. A restoration sequence is a separate, guarded action, not a retry of a failed measurement command.

There is no server-side ownership lock or compare-and-swap in this API. A manual change can race a check/write, occur entirely between observations, or use the same setting as the tool and remain undetectable. Do not run concurrent calibrations or competing control clients. Process termination, power loss, a second Ctrl+C during restoration, OS scheduling, or loss of connectivity can prevent restoration. `confirmed` means matching state/percentage readback, not an independent airflow or physical power measurement.

On `RECOVERY REQUIRED` or an interrupted/crashed process:

1. Inspect protected equipment and cooling immediately. Use independent emergency cooling if needed.
2. Read `initial.json` and any summary, but do not rerun calibration or blindly resend commands.
3. Independently verify the physical controller/channel and determine who currently owns control. Resolve any automation or manual intervention before changing anything.
4. Only after that verification, manually restore the recorded ON/OFF and retained percentage if still appropriate. An initially OFF fan may require a brief ON command at its saved nonzero percentage, followed by OFF.
5. Independently verify state, RPM, and adequate cooling. Restore external automation only under your own separate procedure; the tool never changes it.

Exit codes: 0 for help, successful read-only inspection, or completed/restored calibration; 2 for invalid arguments, refusal, errors, conflicts, or failed restoration; 130 for a caught operator interruption. Check restoration diagnostics even when the primary exit reason is Ctrl+C.

## Repository references and verification scope

The implementation follows:

- `docs/wiki/en/HTTP-API-EN.md`: exact English entity-name paths, GET/POST rules, `speed_level`, true power cut via `turn_off`, JSON examples, and update timing.
- `firmware/en/v2.0/dual-core/ds18b20/config.yaml`: channel-specific source selectors, `Unbound` behavior, 5-second thermal loop, 4-second tachometers, 100 speed levels, and separate fan power switches.

Only documentation/configuration were consulted. No credentials are used. No actual controller, network device, HA instance, or firmware was contacted or changed. Offline tests exercise deterministic calibration, reporting, default read-only behavior, permissions/identity validation, malformed telemetry, ownership conflicts, cancellation, persistence failures, and restoration failures. HTTP protocol tests inject fake connections; hardware interoperability, real timing, physical fan behavior, and network failure behavior still require separately authorized supervised validation.
