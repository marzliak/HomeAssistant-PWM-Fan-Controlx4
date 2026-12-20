"""Offline tests. No sockets or controllers are used."""
import unittest
import math
from unittest.mock import patch
from pathlib import Path
import tempfile
import io
import json
import csv
import xml.etree.ElementTree as ET

import fan_calibration as fc


def setUpModule():
    # Make accidental networking fail the suite, including future tests.
    global network_block
    network_block = patch('socket.socket', side_effect=AssertionError('Network use is forbidden in offline tests.'))
    network_block.start()


def tearDownModule():
    network_block.stop()


class FakeTransport:
    def __init__(self):
        self.calls = []
        self.data = {
            ('text_sensor', 'IP Address'): {'state': '192.0.2.10'},
            ('text_sensor', 'ESPHome Version'): {'state': 'test-version'},
            ('fan', 'Fan 1'): {'state': 'ON', 'value': True, 'speed_level': 60},
            ('select', 'Fan 1 Temp Source F1-Src'): {'state': 'Unbound', 'value': 'Unbound'},
            ('sensor', 'Fan 1 RPM'): {'state': '1800 RPM', 'value': 1800},
        }

    def request(self, method, path):
        from urllib.parse import unquote
        self.calls.append((method, path))
        if method == 'POST':
            return None
        domain, name = unquote(path).strip('/').split('/')
        return dict(id=f'{domain}/{name}', **self.data[domain, name])


class HTTPTests(unittest.TestCase):
    def test_esphome_modern_name_and_object_id_must_agree(self):
        wire = FakeTransport()
        row = {'name_id': 'fan/Fan 4', 'id': 'fan-fan_4', 'value': False,
               'state': 'OFF', 'speed_level': 61}
        wire.request = lambda method, path: row.copy()
        device = fc.HTTPDevice(wire, 4)
        self.assertEqual(device.fan(), fc.FanState(False, 61))
        for key, bad in [('name_id', 'fan/Fan 3'), ('id', 'fan-fan_3')]:
            original = row[key]
            row[key] = bad
            with self.assertRaises(fc.SafetyError):
                device.fan()
            row[key] = original

    def test_http_json_validation_and_size_bound(self):
        from unittest.mock import MagicMock
        for payload in (b'not JSON', b'[]', b'x' * 65537):
            connection = MagicMock()
            connection.getresponse.return_value.status = 200
            connection.getresponse.return_value.read.return_value = payload
            with patch.object(fc.http.client, 'HTTPConnection', return_value=connection):
                with self.assertRaises(fc.SafetyError):
                    fc.HTTPTransport('http://192.0.2.10').request('GET', '/fan/Fan%201')
            self.assertEqual(connection.request.call_count, 1)
            connection.close.assert_called_once()
        connection = MagicMock()
        connection.getresponse.return_value.status = 200
        connection.getresponse.return_value.read.return_value = b'{"value": 42}'
        with patch.object(fc.http.client, 'HTTPConnection', return_value=connection) as factory:
            self.assertEqual(fc.HTTPTransport('http://192.0.2.10', 2).request('GET', '/sensor/test'),
                             {'value': 42})
        factory.assert_called_once_with('192.0.2.10', 80, timeout=2)
        connection.getresponse.return_value.read.assert_called_once_with(65537)

    def device(self, **kwargs):
        transport = FakeTransport()
        device = fc.HTTPDevice(transport, channel=1, expected_ip='192.0.2.10',
                               expected_version='test-version', **kwargs)
        return device, transport

    def test_read_only_device_refuses_commands(self):
        device, transport = self.device()
        self.assertEqual(device.fan(), fc.FanState(True, 60))
        with self.assertRaises(fc.SafetyError):
            device.command(50)
        self.assertFalse(any(method == 'POST' for method, _ in transport.calls))

    def test_explicit_stop_consent_and_identity_required(self):
        for changes in ({'allow_stop': False}, {'expected_ip': '192.0.2.11'},
                        {'expected_version': 'wrong'}, {'expected_version': None}):
            transport = FakeTransport()
            args = dict(channel=1, expected_ip='192.0.2.10',
                        expected_version='test-version', actuate=True, allow_stop=True)
            args.update(changes)
            device = fc.HTTPDevice(transport, **args)
            with self.assertRaises(fc.SafetyError):
                device.command(50)
            self.assertFalse(any(method == 'POST' for method, _ in transport.calls))

    def test_wire_paths_use_turn_off_for_zero_and_encoded_names(self):
        device, transport = self.device(actuate=True, allow_stop=True)
        device.command(25)
        device.command(0)
        self.assertEqual([p for m, p in transport.calls if m == 'POST'], [
            '/fan/Fan%201/turn_on?speed_level=25', '/fan/Fan%201/turn_off'])

    def test_invalid_channel_and_telemetry_refused(self):
        for channel in (0, 5, True, '1'):
            with self.assertRaises(ValueError):
                fc.HTTPDevice(FakeTransport(), channel=channel)
        device, transport = self.device()
        for value in (-1, 101, True, None, '50'):
            transport.data['fan', 'Fan 1']['speed_level'] = value
            with self.assertRaises(fc.SafetyError):
                device.fan()
        transport.data['fan', 'Fan 1']['speed_level'] = 60
        transport.data['fan', 'Fan 1']['state'] = 'OFF'
        with self.assertRaises(fc.SafetyError):
            device.fan()
        transport.data['sensor', 'Fan 1 RPM'] = {'value': math.nan}
        with self.assertRaises(fc.SafetyError):
            device.rpm()

    def test_target_and_timeout_validation_without_network(self):
        for target in ('http://device.invalid', 'http://user:pass@192.0.2.10',
                       'http://192.0.2.10/path', 'http://192.0.2.10?x=1',
                       'https://192.0.2.10', 'http://192.0.2.10#fragment',
                       'http://192.0.2.10:0'):
            with self.assertRaises(ValueError):
                fc.HTTPTransport(target)
        for timeout in (0, 31, math.nan, math.inf):
            with self.assertRaises(ValueError):
                fc.HTTPTransport('http://192.0.2.10', timeout=timeout)

    def test_redirect_or_transport_error_is_never_retried(self):
        from unittest.mock import MagicMock
        for status in (301, 302, 303, 307, 308, 401, 500):
            connection = MagicMock()
            connection.getresponse.return_value.status = status
            with patch.object(fc.http.client, 'HTTPConnection', return_value=connection):
                transport = fc.HTTPTransport('http://192.0.2.10')
                with self.assertRaises(fc.SafetyError):
                    transport.request('POST', '/fan/Fan%201/turn_off')
            self.assertEqual(connection.request.call_count, 1)
        connection = MagicMock()
        connection.request.side_effect = TimeoutError('offline failure')
        with patch.object(fc.http.client, 'HTTPConnection', return_value=connection):
            with self.assertRaises(TimeoutError):
                fc.HTTPTransport('http://192.0.2.10').request('POST', '/fan/Fan%201/turn_off')
        self.assertEqual(connection.request.call_count, 1)


class SimulationTests(unittest.TestCase):
    def test_ignored_command_aborts_without_overwriting(self):
        clock = fc.VirtualClock()
        device = fc.Simulator(clock)
        device.command = lambda percent: device.commands.append(('ignored', percent))
        result = fc.Calibrator(device, clock, fc.Options()).run()
        self.assertEqual(result['status'], 'aborted')
        self.assertEqual(result['restore'], 'skipped_conflict')
        self.assertEqual(device.commands, [('ignored', 100)])

    def test_write_timeout_after_application_uses_guarded_restore_not_retry(self):
        clock = fc.VirtualClock()
        device = fc.Simulator(clock)
        original = device.command
        def command(percent):
            original(percent)
            if percent == 100:
                raise TimeoutError('Write applied but acknowledgement lost')
        device.command = command
        result = fc.Calibrator(device, clock, fc.Options()).run()
        self.assertEqual(result['status'], 'aborted')
        self.assertEqual(result['restore'], 'confirmed')
        self.assertEqual(device.commands, [('turn_on', 100), ('turn_on', 60)])

    def test_stuck_positive_and_disconnected_tachometer_cannot_complete(self):
        for rpm in (0, 1800):
            clock = fc.VirtualClock()
            device = fc.Simulator(clock)
            device.rpm = lambda: rpm
            result = fc.Calibrator(device, clock, fc.Options()).run()
            self.assertEqual(result['status'], 'aborted')
            self.assertEqual(result['restore'], 'confirmed')
            self.assertIsNone(result['recommended_min_percent'])

    def test_initial_snapshot_failure_prevents_all_writes(self):
        clock = fc.VirtualClock()
        device = fc.Simulator(clock)
        def fail(_):
            raise OSError('Disk is full')
        result = fc.Calibrator(device, clock, fc.Options(), checkpoint=fail).run()
        self.assertEqual(result['status'], 'aborted')
        self.assertEqual(device.commands, [])

    def test_sample_recording_failure_still_restores(self):
        clock = fc.VirtualClock()
        device = fc.Simulator(clock)
        def fail(_):
            raise OSError('Disk is full')
        result = fc.Calibrator(device, clock, fc.Options(), record=fail).run()
        self.assertEqual(result['restore'], 'confirmed')
        self.assertEqual(device.fan(), fc.FanState(True, 60))

    def test_mid_run_thermal_binding_is_not_overwritten(self):
        clock = fc.VirtualClock()
        device = fc.Simulator(clock)
        device.source = lambda: 'Temp B' if clock.now() >= 5 else 'Unbound'
        result = fc.Calibrator(device, clock, fc.Options()).run()
        self.assertEqual(result['restore'], 'skipped_conflict')
        self.assertEqual(device.commands, [('turn_on', 100)])

    def test_mid_run_identity_conflict_latches_no_restore(self):
        clock = fc.VirtualClock()
        device = fc.Simulator(clock)
        def identity():
            if clock.now() >= 5:
                raise fc.Conflict('Identity changed')
        device.identity = identity
        result = fc.Calibrator(device, clock, fc.Options()).run()
        self.assertEqual(result['restore'], 'skipped_conflict')
        self.assertEqual(device.commands, [('turn_on', 100)])

    def test_restore_write_failure_is_not_retried(self):
        clock = fc.VirtualClock()
        device = fc.Simulator(clock)
        original = device.command
        def command(percent):
            if percent == 60:
                device.commands.append(('failed_restore', percent))
                raise TimeoutError('Restore outcome is unknown')
            original(percent)
        device.command = command
        def interrupt():
            if device.commands:
                raise KeyboardInterrupt()
            return 1800
        device.rpm = interrupt
        result = fc.Calibrator(device, clock, fc.Options()).run()
        self.assertEqual(result['restore'], 'failed')
        self.assertEqual(device.commands, [('turn_on', 100), ('failed_restore', 60)])
        self.assertIn('recovery', result)

    def test_off_zero_retained_speed_is_refused_before_writes(self):
        clock = fc.VirtualClock()
        device = fc.Simulator(clock)
        device.state = fc.FanState(False, 0)
        result = fc.Calibrator(device, clock, fc.Options()).run()
        self.assertEqual(result['status'], 'aborted')
        self.assertEqual(device.commands, [])

    def test_invalid_initial_telemetry_prevents_first_write(self):
        clock = fc.VirtualClock()
        device = fc.Simulator(clock)
        device.rpm = lambda: math.nan
        result = fc.Calibrator(device, clock, fc.Options()).run()
        self.assertEqual(device.commands, [])
        self.assertEqual(result['status'], 'aborted')

    def test_initial_snapshot_is_saved_before_first_write(self):
        clock = fc.VirtualClock()
        device = fc.Simulator(clock)
        snapshots = []
        def checkpoint(data):
            self.assertEqual(device.commands, [])
            snapshots.append(data)
        result = fc.Calibrator(device, clock, fc.Options(), checkpoint=checkpoint).run()
        self.assertEqual(snapshots[0]['initial'], {'on': True, 'percent': 60})
        self.assertEqual(result['status'], 'complete')

    def test_invalid_timing_is_rejected(self):
        for kwargs in ({'settle': 7}, {'interval': 4}, {'samples': 1},
                       {'repeats': 1}, {'margin': -1}, {'interval': math.nan},
                       {'settle': math.inf}, {'samples': 3.5}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                fc.Options(**kwargs)

    def test_invalid_rpm_aborts_and_restores(self):
        for invalid in (math.nan, math.inf, -1, True, '100', None, 100001):
            clock = fc.VirtualClock()
            device = fc.Simulator(clock)
            initial = device.fan()
            device.rpm = lambda: 3000 if not device.commands or device.fan().percent == 100 else invalid
            result = fc.Calibrator(device, clock, fc.Options()).run()
            self.assertEqual(result['status'], 'aborted', repr(invalid))
            self.assertEqual(result['restore'], 'confirmed')
            self.assertEqual(device.fan(), initial)
            self.assertIn('Invalid RPM', result['error'])

    def test_manual_intervention_is_never_overwritten(self):
        clock = fc.VirtualClock()
        device = fc.Simulator(clock)
        def intervene():
            if device.commands:
                device.state = fc.FanState(True, 73)
            return 1000
        device.rpm = intervene
        result = fc.Calibrator(device, clock, fc.Options()).run()
        self.assertEqual(result['restore'], 'skipped_conflict')
        self.assertEqual(device.commands, [('turn_on', 100)])
        self.assertEqual(device.fan().percent, 73)
        self.assertIn('recovery', result)

    def test_thermal_conflict_prevents_all_writes(self):
        clock = fc.VirtualClock()
        device = fc.Simulator(clock)
        device.source = lambda: 'Temp A'
        result = fc.Calibrator(device, clock, fc.Options()).run()
        self.assertEqual(result['status'], 'aborted')
        self.assertEqual(device.commands, [])

    def test_keyboard_interrupt_restores_initially_off_retained_speed(self):
        clock = fc.VirtualClock()
        device = fc.Simulator(clock)
        device.state = fc.FanState(False, 47)
        device.rotating = False
        initial = device.fan()
        def interrupt():
            if device.commands:
                raise KeyboardInterrupt()
            return 0
        device.rpm = interrupt
        result = fc.Calibrator(device, clock, fc.Options()).run()
        self.assertEqual(result['restore'], 'confirmed')
        self.assertEqual(device.fan(), initial)
        self.assertEqual(device.commands[-2:], [('turn_on', 47), ('turn_off', 0)])

    def test_failed_restore_has_recovery_and_no_retry(self):
        clock = fc.VirtualClock()
        device = fc.Simulator(clock)
        original = device.command
        def command(percent):
            if percent == 60:
                device.commands.append(('failed', 60))
                raise OSError('Simulated transport failure')
            original(percent)
        device.command = command
        result = fc.Calibrator(device, clock, fc.Options()).run()
        self.assertEqual(result['restore'], 'failed')
        self.assertEqual(device.commands.count(('failed', 60)), 1)
        self.assertIn('manually restore', result['recovery'])

    def test_descending_and_repeated_start_are_distinct_and_restore(self):
        clock = fc.VirtualClock()
        device = fc.Simulator(clock)
        initial = device.fan()
        result = fc.Calibrator(device, clock, fc.Options()).run()
        self.assertEqual(result['status'], 'complete')
        self.assertEqual(result['restore'], 'confirmed')
        self.assertEqual(device.fan(), initial)
        self.assertEqual(result['sustained_min_percent'], 20)
        self.assertEqual(result['start_from_rest_percent'], [35, 35, 35])
        self.assertEqual(result['recommended_min_percent'], 45)
        descending = [r for r in result['samples'] if r['phase'] == 'descending']
        self.assertEqual(sorted({r['percent'] for r in descending}, reverse=True),
                         list(range(100, -1, -5)))
        for percent in range(100, -1, -5):
            rows = [r for r in descending if r['percent'] == percent]
            self.assertEqual(len(rows), 3)
            self.assertTrue(all(b['elapsed_s'] - a['elapsed_s'] >= 5
                                for a, b in zip(rows, rows[1:])))
        self.assertTrue(all(command != ('turn_on', 0) for command in device.commands))
        self.assertTrue(all('timestamp_utc' in row for row in descending))


class CLITests(unittest.TestCase):
    def test_authorized_http_cli_end_to_end_with_offline_wire_simulation(self):
        from urllib.parse import parse_qs, unquote, urlsplit
        clock = fc.VirtualClock()
        simulator = fc.Simulator(clock)
        class WireSimulator(FakeTransport):
            def request(self, method, path):
                if method == 'POST':
                    self.calls.append((method, path))
                    url = urlsplit(path)
                    percent = int(parse_qs(url.query)['speed_level'][0]) if url.path.endswith('turn_on') else 0
                    simulator.command(percent)
                    return None
                name = unquote(path)
                if name == '/fan/Fan 1':
                    state = simulator.fan()
                    self.data['fan', 'Fan 1'] = dict(state='ON' if state.on else 'OFF',
                                                   value=state.on, speed_level=state.percent)
                if name == '/sensor/Fan 1 RPM':
                    self.data['sensor', 'Fan 1 RPM']['value'] = simulator.rpm()
                return super().request(method, path)
        transport = WireSimulator()
        transport.host = '192.0.2.10'
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as temporary:
            output = Path(temporary) / 'reports'
            with patch.object(fc, 'HTTPTransport', return_value=transport), patch.object(fc, 'Clock', return_value=clock):
                with patch('sys.stdout', new_callable=io.StringIO), patch('sys.stderr', new_callable=io.StringIO):
                    code = fc.main(['--target', 'http://192.0.2.10', '--channel', '1',
                                    '--expect-ip', '192.0.2.10', '--expect-version', 'test-version',
                                    '--actuate', '--allow-stop', '--output', str(output)])
            self.assertEqual(code, 0)
            result = json.loads((output / 'summary.json').read_text(encoding='utf-8'))
            self.assertFalse(result['simulation'])  # HTTP mode; transport is test-injected.
            self.assertEqual(result['recommended_min_percent'], 45)
            self.assertEqual(result['restore'], 'confirmed')
            self.assertEqual(simulator.fan(), fc.FanState(True, 60))
        self.assertTrue(any(method == 'POST' for method, _ in transport.calls))

    def test_existing_output_is_never_overwritten(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as temporary:
            marker = Path(temporary) / 'keep.txt'
            marker.write_text('untouched', encoding='utf-8')
            with patch.object(fc.Simulator, 'command', side_effect=AssertionError('write')):
                with patch('sys.stderr', new_callable=io.StringIO):
                    self.assertEqual(fc.main(['--simulate', '--output', temporary]), 2)
            self.assertEqual(marker.read_text(encoding='utf-8'), 'untouched')

    def test_simulated_cli_writes_valid_reports_deterministically(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as temporary:
            results = []
            for suffix in ('a', 'b'):
                output = Path(temporary) / suffix
                with patch('sys.stdout', new_callable=io.StringIO):
                    code = fc.main(['--simulate', '--output', str(output)])
                self.assertEqual(code, 0)
                result = json.loads((output / 'summary.json').read_text(encoding='utf-8'))
                self.assertTrue(result['simulation'])
                self.assertEqual(result['restore'], 'confirmed')
                self.assertEqual(result['recommended_min_percent'], 45)
                with (output / 'samples.csv').open(newline='', encoding='utf-8') as stream:
                    rows = list(csv.DictReader(stream))
                self.assertEqual(len(rows), len(result['samples']))
                self.assertEqual(ET.parse(output / 'chart.svg').getroot().tag,
                                 '{http://www.w3.org/2000/svg}svg')
                self.assertTrue((output / 'initial.json').exists())
                results.append(result)
            self.assertEqual(results[0], results[1])

    def test_default_is_help_and_no_network(self):
        with patch.object(fc.http.client, 'HTTPConnection', side_effect=AssertionError('network')):
            with patch('sys.stdout', new_callable=io.StringIO):
                self.assertEqual(fc.main([]), 0)

    def test_unsafe_cli_flags_are_rejected_before_network(self):
        cases = [
            ['--actuate'],
            ['--target', 'http://192.0.2.10', '--channel', '1', '--actuate'],
            ['--target', 'http://192.0.2.10', '--channel', '5'],
            ['--target', 'http://192.0.2.10', '--actuate', '--allow-stop',
             '--expect-ip', '192.0.2.10', '--expect-version', 'test-version'],
            ['--simulate', '--actuate'],
            ['--simulate', '--settle', 'nan'],
            ['--target', 'http://192.0.2.10', '--channel', '1', '--actuate',
             '--allow-stop', '--expect-ip', '192.0.2.11', '--expect-version', 'test-version'],
        ]
        with patch.object(fc.http.client, 'HTTPConnection', side_effect=AssertionError('network')):
            for args in cases:
                with self.subTest(args=args), patch('sys.stderr', new_callable=io.StringIO):
                    with self.assertRaises(SystemExit) as context:
                        fc.main(args)
                    self.assertEqual(context.exception.code, 2)

    def test_target_without_actuation_is_get_only(self):
        transport = FakeTransport()
        with patch.object(fc, 'HTTPTransport', return_value=transport), patch('sys.stdout', new_callable=io.StringIO):
            self.assertEqual(fc.main(['--target', 'http://192.0.2.10', '--channel', '1']), 0)
        self.assertTrue(transport.calls)
        self.assertTrue(all(method == 'GET' for method, _ in transport.calls))


if __name__ == '__main__':
    unittest.main()
