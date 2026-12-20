"""Conservative, dependency-free fan calibration; English firmware only."""
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
import time
import math
import http.client
import ipaddress
import json
import socket
import threading
from urllib.parse import quote, urlsplit
import argparse
import csv
import os
from pathlib import Path
import sys
import uuid


class SafetyError(Exception):
    """Calibration cannot safely continue."""


class Conflict(SafetyError):
    """Another operator or automation may own the fan now."""


@dataclass(frozen=True)
class FanState:
    on: bool
    percent: int


@dataclass(frozen=True)
class Options:
    settle: float = 8
    interval: float = 5
    samples: int = 3
    repeats: int = 3
    margin: int = 10

    def __post_init__(self):
        for name, minimum, maximum in (('settle', 8, 300), ('interval', 5, 60),
                                       ('samples', 3, 20), ('repeats', 3, 10),
                                       ('margin', 0, 50)):
            value = getattr(self, name)
            if (type(value) not in (int, float) or not math.isfinite(value)
                    or not minimum <= value <= maximum
                    or (name in ('samples', 'repeats', 'margin') and type(value) is not int)):
                raise ValueError(f'{name} must be within {minimum}..{maximum}; counts/margin must be integers.')


def valid_rpm(value):
    if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 100000:
        raise SafetyError('Invalid RPM telemetry; expected a finite number in 0..100000.')
    return value


class HTTPTransport:
    """Direct literal-IP HTTP, no proxies, credentials, redirects, or retries."""
    def __init__(self, target, timeout=5):
        url = urlsplit(target)
        if (url.scheme != 'http' or not url.hostname or url.username is not None
                or url.password is not None or url.path not in ('', '/')
                or url.query or url.fragment or any(c.isspace() for c in target)):
            raise ValueError('Target must be an unauthenticated http://literal-IP[:port] origin.')
        self.host = str(ipaddress.ip_address(url.hostname))
        if '%' in self.host:
            raise ValueError('Scoped addresses are not supported.')
        self.port = 80 if url.port is None else url.port
        if not 1 <= self.port <= 65535:
            raise ValueError('Invalid target port.')
        if type(timeout) not in (int, float) or not math.isfinite(timeout) or not 0.1 <= timeout <= 30:
            raise ValueError('Timeout must be finite and within 0.1..30 seconds.')
        self.timeout = timeout

    def request(self, method, path):
        if method not in ('GET', 'POST') or not path.startswith('/') or path.startswith('//'):
            raise ValueError('Invalid request.')
        connection = http.client.HTTPConnection(self.host, self.port, timeout=self.timeout)
        deadline = time.monotonic() + self.timeout
        timer = None
        try:
            connection.connect()  # Literal address: no hostname resolution or proxy.
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError('HTTP deadline exceeded.')
            sock = connection.sock
            def expire():
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
            timer = threading.Timer(remaining, expire)
            timer.daemon = True
            timer.start()
            connection.request(method, path, body=b'' if method == 'POST' else None,
                               headers={'Accept': 'application/json', 'Connection': 'close'})
            response = connection.getresponse()
            if response.status != 200:
                raise SafetyError(f'HTTP {response.status}; redirects, authentication and retries are disabled.')
            # POST bodies are not evidence of successful actuation. The caller must read back.
            if method == 'POST':
                return None
            payload = response.read(65537)
            if time.monotonic() > deadline:
                raise TimeoutError('HTTP deadline exceeded.')
            if len(payload) > 65536:
                raise SafetyError('HTTP response exceeds 64 KiB.')
            try:
                value = json.loads(payload)
            except (ValueError, UnicodeError) as exc:
                raise SafetyError('Invalid JSON telemetry.') from exc
            if not isinstance(value, dict):
                raise SafetyError('Telemetry must be a JSON object.')
            return value
        finally:
            if timer is not None:
                timer.cancel()
                timer.join()
            connection.close()


class HTTPDevice:
    def __init__(self, transport, channel, expected_ip=None, expected_version=None,
                 actuate=False, allow_stop=False):
        if type(channel) is not int or not 1 <= channel <= 4:
            raise ValueError('Channel must be an integer in 1..4.')
        self.transport = transport
        self.channel = channel
        self.expected_ip = expected_ip
        self.expected_version = expected_version
        self.actuate = actuate
        self.allow_stop = allow_stop

    def read(self, domain, name):
        value = self.transport.request('GET', f'/{domain}/{quote(name, safe="")}')
        # Current ESPHome returns a canonical name_id plus a normalized object ID.
        canonical = f'{domain}/{name}'
        normalized = domain + '-' + name.lower().replace(' ', '_')
        if not isinstance(value, dict):
            raise SafetyError('Invalid telemetry object.')
        if 'name_id' in value:
            matches = value['name_id'] == canonical and value.get('id') == normalized
        else:
            matches = value.get('id') == canonical
        if not matches:
            raise SafetyError('Missing or mismatched telemetry entity identity.')
        return value

    def identity(self):
        observed_ip = self.read('text_sensor', 'IP Address').get('state')
        version = self.read('text_sensor', 'ESPHome Version').get('state')
        if (not isinstance(observed_ip, str) or not isinstance(version, str)
                or not version.strip() or version.lower() in ('unknown', 'unavailable')):
            raise SafetyError('Missing target identity telemetry.')
        if self.expected_ip is not None and observed_ip != self.expected_ip:
            raise Conflict('Target IP identity mismatch.')
        if self.expected_version is not None and version != self.expected_version:
            raise Conflict('Target firmware-version identity mismatch.')
        if hasattr(self.transport, 'host') and observed_ip != self.transport.host:
            raise Conflict('Reported IP does not match the pinned target address.')
        return {'ip': observed_ip, 'version': version}

    def source(self):
        name = f'Fan {self.channel} Temp Source F{self.channel}-Src'
        data = self.read('select', name)
        source = data.get('state')
        if source not in ('Unbound', 'Temp A', 'Temp B', 'Temp C', 'Temp D'):
            raise SafetyError('Invalid temperature-source telemetry; no writes are permitted.')
        if 'value' in data and data['value'] != source:
            raise SafetyError('Inconsistent temperature-source telemetry.')
        return source

    def fan(self):
        data = self.read('fan', f'Fan {self.channel}')
        on, percent = data.get('value'), data.get('speed_level')
        if (type(on) is not bool or type(percent) is not int or not 0 <= percent <= 100
                or data.get('state') != ('ON' if on else 'OFF') or (on and percent == 0)):
            raise SafetyError('Invalid fan state/percentage telemetry.')
        return FanState(on, percent)

    def rpm(self):
        return valid_rpm(self.read('sensor', f'Fan {self.channel} RPM').get('value'))

    def command(self, percent):
        if not self.actuate or not self.allow_stop:
            raise SafetyError('Actuation and explicit permission to stop are both required.')
        if not self.expected_ip or not self.expected_version:
            raise SafetyError('Expected IP and firmware-version identity are required.')
        if type(percent) is not int or not 0 <= percent <= 100:
            raise ValueError('Percentage must be an integer in 0..100.')
        self.identity()
        if self.source() != 'Unbound':
            raise Conflict('Thermal automation conflict; no write was sent.')
        path = f'/fan/{quote(f"Fan {self.channel}", safe="")}'
        path += f'/turn_on?speed_level={percent}' if percent else '/turn_off'
        self.transport.request('POST', path)


class Clock:
    def now(self):
        return time.monotonic()

    def timestamp(self):
        return datetime.now(timezone.utc).isoformat()

    def sleep(self, seconds):
        time.sleep(seconds)


class VirtualClock:
    def __init__(self):
        self.seconds = 0.0

    def now(self):
        return self.seconds

    def timestamp(self):
        return datetime.fromtimestamp(946684800 + self.seconds, timezone.utc).isoformat()

    def sleep(self, seconds):
        self.seconds += seconds


class Simulator:
    """Deterministic hysteretic fan: starts at 35%, sustains at 20%."""
    def __init__(self, clock):
        self.clock = clock
        self.state = FanState(True, 60)
        self.rotating = True
        self.commands = []

    def identity(self):
        return None

    def source(self):
        return 'Unbound'

    def fan(self):
        return self.state

    def rpm(self):
        return float(self.state.percent * 30 if self.rotating else 0)

    def command(self, percent):
        self.commands.append(('turn_on' if percent else 'turn_off', percent))
        self.state = FanState(bool(percent), percent if percent else self.state.percent)
        self.rotating = bool(percent) and percent >= (20 if self.rotating else 35)


class Calibrator:
    def __init__(self, device, clock, options, record=None, checkpoint=None):
        self.device = device
        self.clock = clock
        self.options = options
        self.record = record or (lambda row: None)
        self.checkpoint = checkpoint or (lambda data: None)
        self.expected = None
        self.initial = None
        self.dirty = False
        self.conflict = False
        self.rows = []
        self.started = clock.now()

    def guard(self):
        try:
            self.device.identity()
        except Conflict:
            self.conflict = True
            raise
        if self.device.source() != 'Unbound':
            self.conflict = True
            raise Conflict('Thermal automation is bound; no writes are permitted.')
        state = self.device.fan()
        if self.expected is not None and state != self.expected:
            self.conflict = True
            raise Conflict('Fan state changed outside this tool; no further writes are permitted.')
        return state

    def set_percent(self, percent):
        assert self.expected is not None
        self.guard()
        self.expected = FanState(bool(percent), percent if percent else self.expected.percent)
        self.dirty = True
        try:
            self.device.command(percent)
        except Conflict:
            self.conflict = True
            raise
        self.guard()

    def wait(self, seconds):
        end = self.clock.now() + seconds
        while self.clock.now() < end:
            self.clock.sleep(min(5, end - self.clock.now()))
            self.guard()

    def measure(self, phase, percent, trial=0):
        self.set_percent(percent)
        self.wait(self.options.settle)
        rpms = []
        for index in range(self.options.samples):
            self.wait(self.options.interval)
            rpm = self.device.rpm()
            self.guard()
            valid_rpm(rpm)
            row = dict(timestamp_utc=self.clock.timestamp(),
                       elapsed_s=round(self.clock.now() - self.started, 6),
                       phase=phase, trial=trial, percent=percent,
                       sample=index + 1, rpm=rpm)
            self.rows.append(row)
            self.record(row)
            rpms.append(rpm)
        return rpms

    def restore(self):
        if not self.dirty:
            return 'not_needed'
        if self.conflict:
            return 'skipped_conflict'
        assert self.expected is not None and self.initial is not None
        self.guard()
        if self.expected != self.initial:
            # ESPHome retains the last speed while OFF. Restore that speed first.
            if self.expected.percent != self.initial.percent or self.initial.on:
                self.set_percent(self.initial.percent)
            if not self.initial.on:
                self.set_percent(0)
        if self.guard() != self.initial:
            raise SafetyError('Initial state was not restored.')
        return 'confirmed'

    def run(self):
        result: dict = dict(status='aborted', restore='not_needed', samples=self.rows,
                      sustained_min_percent=None, start_from_rest_percent=[],
                      recommended_min_percent=None, margin_percent=self.options.margin)
        try:
            self.initial = self.guard()
            self.expected = self.initial
            result['initial'] = dict(on=self.initial.on, percent=self.initial.percent)
            valid_rpm(self.device.rpm())
            self.guard()
            if self.initial.percent == 0:
                raise SafetyError('Retained speed is zero and cannot be restored through this API.')
            self.checkpoint(dict(initial=result['initial'], options=asdict(self.options),
                                 timestamp_utc=self.clock.timestamp(),
                                 recovery='Inspect cooling and ownership before manually restoring this initial state. '
                                          'Never blindly resend commands after a crash.'))
            sustained = []
            stalled = False
            for percent in range(100, -1, -5):
                rpms = self.measure('descending', percent)
                rotating = all(rpm > 0 for rpm in rpms)
                if percent == 100 and not rotating:
                    raise SafetyError('Fan does not rotate reliably at full speed.')
                if percent and rotating and not stalled:
                    sustained.append(percent)
                elif percent:
                    stalled = True
                if percent == 0 and any(rpms):
                    raise SafetyError('Fan did not stop after turn_off.')
            result['sustained_min_percent'] = min(sustained)
            for trial in range(1, self.options.repeats + 1):
                threshold = None
                for percent in range(5, 101, 5):
                    if any(self.measure('rest', 0, trial)):
                        raise SafetyError('Start trial is not at rest.')
                    if all(rpm > 0 for rpm in self.measure('start', percent, trial)):
                        threshold = percent
                        break
                if threshold is None:
                    raise SafetyError('No repeatable start from rest was found.')
                result['start_from_rest_percent'].append(threshold)
            required = max(result['start_from_rest_percent'] + [min(sustained)])
            result['recommended_min_percent'] = min(100, required + self.options.margin)
            result['margin_capped'] = required + self.options.margin > 100
            result['status'] = 'complete'
        except (Exception, KeyboardInterrupt) as exc:
            result['error'] = 'Interrupted by operator.' if isinstance(exc, KeyboardInterrupt) else str(exc)
        finally:
            try:
                result['restore'] = self.restore()
            except (Exception, KeyboardInterrupt) as exc:
                result['restore'] = 'failed'
                result['restore_error'] = str(exc) or 'Interrupted during restoration.'
            if result['restore'] in ('failed', 'skipped_conflict'):
                result['status'] = 'aborted'
                result['recovery'] = (
                    'Do not rerun calibration or blindly resend commands. Inspect the selected '
                    'fan locally, check cooling immediately, and resolve ownership/automation. '
                    'After independently verifying the target and safety, manually restore the '
                    f'initial state {result.get("initial", "unknown")}; verify state and RPM. '
                    'An initially OFF fan may need its retained percentage set while ON before '
                    'turn_off. No restoration retry was attempted.')
        return result


def save_json(path, value):
    """Persist a complete JSON file, refusing to replace an existing report."""
    with path.open('x', encoding='utf-8', newline='\n') as stream:
        json.dump(value, stream, indent=2, allow_nan=False)
        stream.write('\n')
        stream.flush()
        os.fsync(stream.fileno())


def save_chart(path, result):
    rows = result['samples']
    maximum = max([r['rpm'] for r in rows] + [1])
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 500" role="img">',
             '<title>Fan calibration RPM samples</title>',
             '<rect width="800" height="500" fill="white"/>',
             '<g font-family="sans-serif" font-size="14" fill="#222">',
             '<text x="60" y="25">Fan calibration - independent RPM samples</text>',
             '<path d="M60 55 V420 H760" fill="none" stroke="#222"/>',
             '<text x="370" y="465">Commanded PWM (%)</text>',
             '<text x="5" y="45">RPM</text>',
             '<text x="60" y="490" fill="#1766b0">Descending</text>',
             '<text x="210" y="490" fill="#b44b00">Start from rest</text>',
             '<text x="380" y="490" fill="#777">Rest confirmation</text>']
    for percent in range(0, 101, 10):
        x = 60 + percent * 7
        parts.append(f'<text x="{x}" y="443">{percent}</text>')
    for tick in range(5):
        rpm = maximum * tick / 4
        y = 420 - tick * 85
        parts.append(f'<text x="3" y="{y:.1f}">{rpm:.0f}</text>')
    for row in rows:
        x = 60 + row['percent'] * 7
        y = 420 - row['rpm'] / maximum * 340
        color = {'descending': '#1766b0', 'start': '#b44b00', 'rest': '#777'}[row['phase']]
        parts.append(f'<circle cx="{x}" cy="{y:.2f}" r="3" fill="{color}" fill-opacity="0.5"/>')
    parts.extend(['</g>', '</svg>'])
    with path.open('x', encoding='utf-8', newline='\n') as stream:
        stream.write('\n'.join(parts) + '\n')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--simulate', action='store_true', help='Offline deterministic calibration with virtual time.')
    mode.add_argument('--target', help='Literal-IP HTTP origin; GET-only unless --actuate is supplied.')
    parser.add_argument('--channel', type=int, choices=range(1, 5), help='Explicit physical channel, 1..4.')
    parser.add_argument('--actuate', action='store_true', help='Permit real fan writes and automatic restoration.')
    parser.add_argument('--allow-stop', action='store_true', help='Explicitly permit repeated power cuts and stalls.')
    parser.add_argument('--expect-ip', help='Exact independently verified IP Address sensor text.')
    parser.add_argument('--expect-version', help='Exact independently verified ESPHome Version sensor text.')
    parser.add_argument('--timeout', type=float, default=5, help='Per-request deadline, 0.1..30 seconds (default: 5).')
    parser.add_argument('--settle', type=float, default=8, help='Settling time, 8..300 seconds (default: 8).')
    parser.add_argument('--interval', type=float, default=5, help='RPM spacing, 5..60 seconds (default: 5).')
    parser.add_argument('--samples', type=int, default=3, help='Independent samples per setting, 3..20.')
    parser.add_argument('--repeats', type=int, default=3, help='Independent start-from-rest sweeps, 3..10.')
    parser.add_argument('--margin', type=int, default=10, help='Recommended margin in percentage points, 0..50.')
    parser.add_argument('--output', type=Path, help='New report directory; existing directories are refused.')
    args = parser.parse_args(argv)
    if args.simulate and (args.actuate or args.allow_stop or args.expect_ip or args.expect_version):
        parser.error('Simulation cannot be combined with real-device permissions or identity.')
    if args.actuate and (not args.target or not args.allow_stop or not args.expect_ip or not args.expect_version):
        parser.error('Real actuation requires --target, --channel, --allow-stop, --expect-ip and --expect-version.')
    if args.target and args.channel is None:
        parser.error('A physical --channel in 1..4 must be explicitly selected.')
    if not args.target and not args.simulate:
        if args.allow_stop or args.expect_ip or args.expect_version:
            parser.error('Real-device options require --target.')
        parser.print_help()
        return 0
    try:
        options = Options(args.settle, args.interval, args.samples, args.repeats, args.margin)
        if args.simulate:
            device = Simulator(VirtualClock())
            clock = device.clock
        else:
            transport = HTTPTransport(args.target, args.timeout)
            if args.actuate and args.expect_ip != transport.host:
                parser.error('--expect-ip must exactly match the literal target address.')
            device = HTTPDevice(transport, args.channel, args.expect_ip, args.expect_version,
                                args.actuate, args.allow_stop)
            clock = Clock()
    except ValueError as exc:
        parser.error(str(exc))
    try:
        if not args.simulate and not args.actuate:
            inspection = dict(mode='read_only', identity=device.identity(),
                              fan=asdict(device.fan()), source=device.source(), rpm=device.rpm())
            print(json.dumps(inspection, indent=2, allow_nan=False))
            return 0
        output = args.output or Path(__file__).resolve().parent / 'runs' / f'run-{uuid.uuid4().hex}'
        output.mkdir(parents=True, exist_ok=False)
        if not args.simulate:
            print('WARNING: Repeated stalls and power cuts are authorized. Keep cooling under observation.',
                  file=sys.stderr, flush=True)
        print(f'Reports: {output.resolve()}', flush=True)
        fields = ['timestamp_utc', 'elapsed_s', 'phase', 'trial', 'percent', 'sample', 'rpm']
        with (output / 'samples.csv').open('x', encoding='utf-8', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            stream.flush()
            os.fsync(stream.fileno())
            def record(row):
                writer.writerow(row)
                stream.flush()
                os.fsync(stream.fileno())
            def checkpoint(data):
                data['simulation'] = args.simulate
                data['channel'] = args.channel or 1
                save_json(output / 'initial.json', data)
                print(f'Initial state saved: {data["initial"]}', flush=True)
            result = Calibrator(device, clock, options, record, checkpoint).run()
        result.update(simulation=args.simulate, channel=args.channel or 1, options=asdict(options))
        # Emit recovery before report writes: a full disk must not hide a failed restoration.
        print(f'Calibration: {result["status"]}; restoration: {result["restore"]}', flush=True)
        if result.get('error'):
            print(f'Error: {result["error"]}', file=sys.stderr, flush=True)
        if result.get('recovery'):
            print(f'RECOVERY REQUIRED: {result["recovery"]}', file=sys.stderr, flush=True)
        save_json(output / 'summary.json', result)
        save_chart(output / 'chart.svg', result)
        if result['status'] == 'complete':
            print(f'Recommended minimum: {result["recommended_min_percent"]}% (not applied).')
            return 0
        return 130 if result.get('error') == 'Interrupted by operator.' else 2
    except (Exception, KeyboardInterrupt) as exc:
        print(f'Error: {str(exc) or "Interrupted."} '
              'If calibration began, inspect cooling and the saved initial.json; do not blindly retry.',
              file=sys.stderr, flush=True)
        return 130 if isinstance(exc, KeyboardInterrupt) else 2


if __name__ == '__main__':
    sys.exit(main())
