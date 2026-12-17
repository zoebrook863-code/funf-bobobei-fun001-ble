from pathlib import Path
import json
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from fun001_core import ControlRejected
from fun001_service import ControlClient, ControlState, prepare_standing_write
from standing_permit import CHANNELS, StandingPermit
from test_fun001_core import FakeClock, FakeLink


class StandingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.directory = Path(self.temp.name) / 'permission'
        self.permit = StandingPermit(self.directory)
        self.clock = FakeClock()
        self.link = FakeLink()
        self.states = []
        self.state = self.build(self.permit, self.link)

    def build(self, permit, link=None):
        state = ControlState(link or FakeLink(), clock=self.clock,
                             nonzero_allowed=lambda: True, permit=permit)
        self.states.append(state)
        return state

    def tearDown(self):
        for state in self.states:
            worker = state.connect_worker
            if worker:
                worker.join(3)
            state.close()
        self.temp.cleanup()

    def ready(self, state=None):
        state = state or self.state
        state.tick()
        if state.connect_worker:
            state.connect_worker.join(3)
            self.assertFalse(state.connect_worker.is_alive())
        self.assertTrue(state.status()['authorization_active'])

    def enable(self):
        self.state.enable_standing()
        self.ready()

    def output(self, state=None, key='output'):
        state = state or self.state
        return state.execute('set_state', {
            'session_id': state.session_id, 'key': key,
            'state': {'suction': {'level': 1}, 'vibration': {'level': 1}}}, 'client')

    def write_custom_permission(self, *, pending=False):
        data = self.permit.snapshot()
        data.pop('generation')
        data.update(enabled=True, output_pending=pending, channels={
            'suction': {'cap': 100, 'modes': [1, 2, 3, 4]},
            'vibration': {'cap': 100, 'modes': [1, 2, 3, 4]},
            'electric': {'cap': 37, 'modes': [1, 2, 3, 4]},
        })
        self.permit.path.write_text(json.dumps(data), encoding='utf-8')
        return data

    def test_custom_profile_restores_all_modes_and_enforces_caps(self):
        data = self.write_custom_permission()
        permit = StandingPermit(self.directory)
        state = self.build(permit)
        self.ready(state)
        self.assertEqual(permit.snapshot()['channels'], data['channels'])
        for mode in range(1, 5):
            result = state.execute('set_state', {
                'session_id': state.session_id, 'key': f'custom-mode-{mode}',
                'state': {name: {'level': 100, 'mode': mode} for name in CHANNELS}}, 'client')
            self.assertEqual(result['outcome'], 'gatt_ack')
            self.assertEqual([result['state'][name]['level'] for name in CHANNELS], [100, 100, 37])
            self.assertTrue(all(value['mode'] == mode for value in result['state'].values()))
        state.close()
        self.assertEqual(StandingPermit(self.directory).snapshot()['channels'], data['channels'])

    def test_custom_profile_keeps_unclean_output_suspended(self):
        data = self.write_custom_permission(pending=True)
        permit = StandingPermit(self.directory)
        self.assertEqual(permit.snapshot()['suspended_reason'], 'unclean_output')
        self.assertEqual(permit.snapshot()['channels'], data['channels'])
        state = self.build(permit)
        self.assertFalse(state.status()['authorization_active'])
        self.assertEqual(state.link.connect_count, 0)

    def test_invalid_custom_profile_is_rejected(self):
        invalid = [
            {'cap': True, 'modes': [1]}, {'cap': -1, 'modes': [1]},
            {'cap': 101, 'modes': [1]}, {'cap': 1, 'modes': []},
            {'cap': 1, 'modes': [True]}, {'cap': 1, 'modes': [5]},
            {'cap': 1, 'modes': [1, 1]}, {'cap': 1, 'modes': 'all'},
            {'cap': 1, 'modes': [1], 'extra': True}, None,
        ]
        for profile in invalid:
            with self.subTest(profile=profile):
                data = self.write_custom_permission()
                data['channels']['electric'] = profile
                self.permit.path.write_text(json.dumps(data), encoding='utf-8')
                with self.assertRaises(ValueError):
                    StandingPermit(self.directory)

    def test_disabled_permission_does_not_connect(self):
        self.clock.now += 3600
        self.assertFalse(self.state.status()['standing_enabled'])
        self.assertEqual(self.link.connect_count, 0)

    def test_standing_has_no_twenty_minute_expiry(self):
        self.enable()
        session = self.state.session_id
        self.clock.now += 48 * 3600
        status = self.state.status()
        self.assertEqual(status['session_id'], session)
        self.assertEqual(status['authorization_mode'], 'standing')
        self.assertEqual(json.loads(json.dumps(status['authorized_channels'])), CHANNELS)
        json.dumps(status, allow_nan=False)

    def test_clean_restart_restores_permission_at_zero(self):
        self.enable()
        old = self.state.session_id
        self.state.close()
        new = self.build(StandingPermit(self.directory))
        self.ready(new)
        self.assertNotEqual(new.session_id, old)
        self.assertEqual(new.controller.desired_level, 0)
        self.assertEqual(len(new.link.frames), 1)

    def test_local_revoke_survives_restart(self):
        self.enable()
        self.state.revoke_standing()
        self.clock.now += 10000
        self.assertFalse(self.state.status()['authorization_active'])
        new = self.build(StandingPermit(self.directory))
        self.assertFalse(new.status()['standing_enabled'])
        self.assertEqual(new.link.connect_count, 0)

    def test_stop_zeroes_then_allows_a_new_zero_session(self):
        self.enable()
        old = self.state.session_id
        self.output()
        self.state.execute('stop', {'session_id': old}, 'client')
        self.assertIsNone(self.state.session_id)
        self.assertTrue(self.permit.snapshot()['enabled'])
        self.clock.now += 5
        self.ready()
        self.assertNotEqual(self.state.session_id, old)
        self.assertEqual(self.state.controller.desired_level, 0)

    def test_emergency_disables_standing_permission(self):
        self.enable()
        self.output()
        self.state.execute('emergency_stop', {}, 'another-client')
        self.clock.now += 5
        self.assertFalse(self.state.status()['standing_enabled'])
        self.assertFalse(StandingPermit(self.directory).snapshot()['enabled'])

    def test_release_control_disables_standing_permission(self):
        self.enable()
        self.state.execute('release_control', {'session_id': self.state.session_id}, 'client')
        self.assertFalse(self.permit.snapshot()['enabled'])

    def test_output_is_journaled_and_zero_clears_marker(self):
        self.enable()
        self.assertEqual(self.output()['outcome'], 'gatt_ack')
        self.assertTrue(json.loads(self.permit.path.read_text())['output_pending'])
        self.state.execute('set_state', {'session_id': self.state.session_id,
                                        'state': {}, 'key': 'zero'}, 'client')
        self.assertFalse(json.loads(self.permit.path.read_text())['output_pending'])

    def test_unclean_restart_requires_owner_recovery(self):
        self.enable()
        self.output()
        restored = StandingPermit(self.directory)
        self.assertEqual(restored.snapshot()['suspended_reason'], 'unclean_output')
        new = self.build(restored)
        self.assertFalse(new.status()['authorization_active'])
        self.assertTrue(new.status()['manual_power_off_required'])
        self.assertEqual(new.link.connect_count, 0)

    def test_idle_disconnect_reconnects_without_replaying_output(self):
        self.enable()
        old = self.state.session_id
        self.link.connected = False
        self.link.lost = True
        self.clock.now += 5
        self.state.tick()
        self.clock.now += 5
        self.ready()
        self.assertNotEqual(self.state.session_id, old)
        self.assertEqual(self.state.controller.desired_level, 0)
        self.assertEqual(len(self.link.frames), 2)

    def test_nonzero_disconnect_suspends_auto_reconnect(self):
        self.enable()
        self.output()
        self.link.connected = False
        self.link.lost = True
        self.clock.now += 5
        status = self.state.status()
        self.assertFalse(status['authorization_active'])
        self.assertEqual(status['standing_suspended'], 'unknown_execution')
        self.assertTrue(status['manual_power_off_required'])
        self.assertEqual(self.link.connect_count, 1)

    def test_unknown_write_remains_suspended_after_cleanup(self):
        self.enable()
        self.link.fail_writes = ['unknown']
        self.assertEqual(self.output()['outcome'], 'unknown')
        self.clock.now += 5
        self.assertFalse(self.state.status()['authorization_active'])
        self.assertEqual(StandingPermit(self.directory).snapshot()['suspended_reason'],
                         'unknown_execution')

    def test_owner_recovery_requires_a_new_zero_barrier(self):
        self.enable()
        self.link.fail_writes = ['unknown']
        self.output()
        self.state.status()
        before = len(self.link.frames)
        self.state.enable_standing()
        self.ready()
        self.assertGreater(len(self.link.frames), before)
        self.assertFalse(self.state.controller.unknown_latched)
        self.assertIsNone(self.permit.snapshot()['suspended_reason'])

    def test_command_ttl_remains_active_in_standing_mode(self):
        self.enable()
        self.output()
        self.clock.now += 1
        self.state.tick()
        self.assertEqual(self.state.controller.desired_level, 0)
        self.assertEqual(self.state.controller.reason, 'command_ttl')
        self.assertTrue(self.permit.snapshot()['enabled'])

    def test_ttl_has_a_reconnect_delay_for_cleanup_observation(self):
        self.enable()
        self.output()
        self.clock.now += 1
        self.state.tick()
        status = self.state.status()
        self.assertFalse(status['authorization_active'])
        self.assertEqual(status['standing_retry_after'], 5)
        self.assertEqual(self.link.connect_count, 1)

    def test_timed_mcp_cleanup_recognizes_ttl_stop_before_reconnection(self):
        import fun001_mcp
        self.enable()
        state = self.state
        class DirectClient:
            def request(self, action, arguments=None):
                return state.execute(action, arguments or {}, 'client')
        def wait(seconds):
            self.clock.now += seconds
            self.state.tick()
        result = fun001_mcp.run_state_seconds(DirectClient(), {
            'session_id': self.state.session_id, 'seconds': 1,
            'state': {'suction': {'level': 1}, 'vibration': {'level': 1}}},
            clock=self.clock, wait=wait)
        self.assertEqual(result['outcome'], 'gatt_ack')
        self.assertEqual(result['zero_outcome'], 'gatt_ack')
        self.assertEqual(result['source'], 'resident_command_ttl_stop')

    def test_revoke_fences_inflight_connection(self):
        entered, release = threading.Event(), threading.Event()
        original = self.link.ensure_connected
        def blocked_connect():
            entered.set()
            release.wait(3)
            original()
        self.link.ensure_connected = blocked_connect
        self.state.enable_standing()
        self.assertTrue(entered.wait(2))
        worker = threading.Thread(target=self.state.revoke_standing)
        worker.start()
        try:
            deadline = time.monotonic() + 2
            while self.permit.snapshot()['enabled'] and time.monotonic() < deadline:
                time.sleep(.01)
            self.assertFalse(self.permit.snapshot()['enabled'])
        finally:
            release.set()
            worker.join(3)
        self.assertFalse(worker.is_alive())
        self.state.connect_worker.join(3)
        self.assertFalse(self.state.status()['authorization_active'])

    def test_status_remains_responsive_during_connect(self):
        entered, release = threading.Event(), threading.Event()
        original = self.link.ensure_connected
        def blocked_connect():
            entered.set()
            release.wait(3)
            original()
        self.link.ensure_connected = blocked_connect
        self.state.enable_standing()
        self.assertTrue(entered.wait(2))
        try:
            started = time.monotonic()
            status = self.state.status()
            self.assertLess(time.monotonic() - started, .5)
            self.assertTrue(status['standing_connecting'])
        finally:
            release.set()

    def test_invalid_permission_file_fails_closed(self):
        self.permit.path.write_text('{"enabled":true}')
        with self.assertRaises(ValueError):
            StandingPermit(self.directory)

    def test_boolean_profile_values_fail_closed(self):
        data = self.permit.snapshot()
        data.pop('generation')
        data['channels']['suction']['cap'] = True
        self.permit.path.write_text(json.dumps(data))
        with self.assertRaises(ValueError):
            StandingPermit(self.directory)

    def test_revocation_storage_failure_still_stops_output(self):
        self.enable()
        self.output()
        with patch.object(self.permit, '_save', side_effect=OSError('synthetic')):
            with self.assertRaises(ControlRejected):
                self.state.revoke_standing()
        self.assertFalse(self.permit.snapshot()['enabled'])
        self.assertEqual(self.state.controller.desired_level, 0)

    def test_journal_failure_prevents_a_nonzero_write(self):
        self.enable()
        before = len(self.link.frames)
        with patch.object(self.permit, '_save', side_effect=OSError('synthetic')):
            self.assertEqual(self.output()['outcome'], 'unknown')
        zero_body = self.link.frames[0][1:]
        self.assertTrue(all(frame[1:] == zero_body for frame in self.link.frames[before:]))

    def test_standing_idle_does_not_hold_the_sleep_guard(self):
        from test_fun001_core import FakeSleepGuard
        guard = FakeSleepGuard()
        self.state.controller.sleep_guard = guard
        self.enable()
        self.assertFalse(guard.engaged)
        self.output()
        self.state.tick()
        self.assertTrue(guard.engaged)

    def test_api_cannot_enable_or_expand_permission(self):
        for action in ('authorize', 'enable_standing', 'permit'):
            with self.assertRaises(ControlRejected):
                self.state.execute(action, {}, 'client')
        self.assertFalse(self.permit.snapshot()['enabled'])

    def test_selected_caps_and_modes_are_enforced(self):
        self.enable()
        result = self.state.execute('set_state', {'session_id': self.state.session_id,
            'state': {'suction': {'level': 100}, 'vibration': {'level': 100},
                      'electric': {'level': 100}}, 'key': 'caps'}, 'client')
        self.assertEqual([result['state'][name]['level'] for name in CHANNELS], [1, 1, 0])
        with self.assertRaises(ControlRejected):
            self.state.execute('set_state', {'session_id': self.state.session_id,
                'state': {'suction': {'level': 1, 'mode': 2}}, 'key': 'mode'}, 'client')


class OnDemandStandingTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.permit = StandingPermit(Path(temp.name) / 'permit')
        self.link = FakeLink()
        self.clock = FakeClock()
        self.state = ControlState(self.link, clock=self.clock, permit=self.permit,
                                  nonzero_allowed=lambda: True, standing_on_demand=True)
        self.addCleanup(self.state.close)
        self.state.enable_standing()

    def request(self, action, args=None):
        return self.state.execute(action, args or {}, 'synthetic')

    def test_idle_and_zero_do_not_connect_then_nonzero_connects_and_releases(self):
        status = self.request('status')
        session = status['session_id']
        self.assertTrue(session)
        self.assertFalse(status['authorization_active'])
        self.assertFalse(status['link_connected'])
        self.clock.now += 120
        self.state.tick()
        prepare_standing_write(self.request, session, 'set_intensity', {'level': 0})
        with self.assertRaises(ControlRejected):
            self.request('set_intensity', {'session_id': session, 'level': 0, 'key': 'idle-zero'})
        self.assertEqual(self.link.connect_count, 0)
        args = {'function': 'suction', 'mode': 1, 'level': 1, 'key': 'start'}
        prepare_standing_write(self.request, session, 'set_intensity', args)
        self.assertEqual(self.link.connect_count, 1)
        self.assertEqual(len(self.link.frames), 1)  # Zero barrier.
        result = self.request('set_intensity', {'session_id': session, **args})
        self.assertEqual(result['outcome'], 'gatt_ack')
        zero = self.request('set_intensity', {'session_id': session, 'level': 0, 'key': 'end'})
        self.assertEqual(zero['outcome'], 'gatt_ack')
        self.assertEqual(len(self.link.frames), 3)
        self.assertFalse(self.link.connected)
        self.assertNotEqual(self.request('status')['session_id'], session)
        self.clock.now += 120
        self.state.tick()
        self.assertEqual(self.link.connect_count, 1)
        self.assertTrue(self.permit.snapshot()['enabled'])

    def test_rejected_and_suspended_commands_leave_bluetooth_idle(self):
        session = self.request('status')['session_id']
        for args in ({'function': 'electric', 'level': 1},
                     {'function': 'suction', 'mode': 2, 'level': 1},
                     {'function': 'suction', 'level': 101}):
            with self.subTest(args=args), self.assertRaises(ControlRejected):
                prepare_standing_write(self.request, session, 'set_intensity', args)
        self.permit.suspend()
        state = self.request('status')
        self.assertIsNone(state['session_id'])
        self.assertTrue(state['manual_power_off_required'])
        self.assertEqual(self.link.connect_count, 0)

    def test_unavailable_device_rotates_standby_without_retrying(self):
        self.link.fail_connect = 'bound_device_not_found'
        session = self.request('status')['session_id']
        with self.assertRaises(ControlRejected):
            prepare_standing_write(self.request, session, 'set_intensity', {'level': 1})
        self.assertEqual(self.link.frames, [])
        self.clock.now += 120
        status = self.request('status')
        self.assertFalse(status['manual_power_off_required'])
        self.assertNotEqual(status['session_id'], session)
        self.assertEqual(self.link.connect_count, 1)

    def test_abandoned_connection_expires_and_disconnects(self):
        session = self.request('status')['session_id']
        prepare_standing_write(self.request, session, 'set_intensity', {'level': 1})
        self.clock.now += 3
        status = self.request('status')
        self.assertFalse(status['link_connected'])
        self.assertNotEqual(status['session_id'], session)
        self.assertEqual(self.link.connect_count, 1)

    def test_timed_mcp_uses_standby_session_and_returns_zero_after_release(self):
        from fun001_mcp import run_seconds
        test = self

        class FakeControlClient(ControlClient):
            def request(self, action, arguments=None):
                return test.request(action, arguments)

        def wait(seconds):
            self.clock.now += seconds

        session = self.request('status')['session_id']
        result = run_seconds(FakeControlClient(), {'session_id': session,
                             'function': 'suction', 'level': 1, 'seconds': 1},
                             clock=self.clock, wait=wait)
        self.assertEqual(result['execution_outcome'], 'gatt_ack')
        self.assertEqual(result['zero_outcome'], 'gatt_ack')
        self.assertEqual(self.link.connect_count, 1)
        self.assertFalse(self.link.connected)


if __name__ == '__main__':
    unittest.main()
