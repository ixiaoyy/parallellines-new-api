"""Verify the release entry's write boundary with simulated Compose and a fake private overlay."""

import copy
import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import patch


SPEC = importlib.util.spec_from_file_location('release_image', Path(__file__).with_name('release-image.py'))
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)
PIN = 'registry.example.invalid/newapi@sha256:' + 'a' * 64
BASE = '/opt/gateway/compose.yaml'


class Overlay:
    def is_absolute(self):
        return True

    def is_file(self):
        return True

    def is_symlink(self):
        return False

    def __str__(self):
        return '/data/releases/reviewed-image.yaml'


class FakeHost:
    def __init__(self):
        self.started = False
        self.calls = []
        self.decision = 'ready_for_review'
        self.base = {'name': 'gateway', 'services': {'newapi': {'image': 'old', 'environment': {'WORKSPACE_AI_ENABLED': 'false'}},
                                                   'redis': {'image': 'redis'}}}
        self.proposed = copy.deepcopy(self.base)
        self.proposed['services']['newapi']['image'] = PIN

    def preflight(self, plan):
        self.calls.append(('preflight',))
        return {'verified': True, 'decision': self.decision, 'writes': False}

    def inspect(self, reference):
        self.calls.append(('inspect', reference))
        return 'sha256:' + 'b' * 64

    def compose(self, files, *argv):
        self.calls.append(argv)
        if argv[:2] == ('config', '--hash'):
            return 'newapi ' + ('c' if files == BASE else 'd') * 64
        if argv[:2] == ('config', '--format'):
            return json.dumps(self.base if files == BASE else self.proposed)
        if argv[0] != 'up':
            raise AssertionError('unsupported command')

    def wait_healthy(self, plan):
        self.calls.append(('health',))
        return {'verified': True, 'decision': 'skip_unchanged', 'writes': False}


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.host = FakeHost()
        self.plan = {'scope': {'project': 'gateway'}, 'before': {'compose_hash': 'c' * 64},
                     'target': {'compose_hash': 'd' * 64, 'image': 'sha256:' + 'b' * 64}}

    def run_release(self, apply=False, contents=None):
        # Windows test runner: don't require actual POSIX filesystem paths.
        with patch.object(MODULE, 'Path', create=True) as paths, patch.object(
                MODULE, 'read_small', return_value=MODULE.overlay(PIN) if contents is None else contents):
            paths.return_value.is_absolute.return_value = True
            return MODULE.guarded_release(self.plan, BASE, Overlay(), PIN, apply, self.host)

    def test_same_healthy_image_skips_recreation(self):
        self.host.decision = 'skip_unchanged'
        response = self.run_release(apply=True)
        self.assertFalse(response['activated'])
        self.assertFalse(any(cmd[0] == 'up' for cmd in self.host.calls))

    def test_same_healthy_image_rejects_a_different_compose_target(self):
        self.host.decision = 'skip_unchanged'
        self.plan['target']['compose_hash'] = 'f' * 64
        with self.assertRaisesRegex(MODULE.BLOCK, '^effective_compose_hash_changed$'):
            self.run_release(apply=True)
        self.assertFalse(self.host.started)

    def test_dry_run_never_recreates_app(self):
        response = self.run_release()
        self.assertEqual(response['decision'], 'ready_image_only')
        self.assertFalse(self.host.started)
        self.assertFalse(any(cmd[0] == 'up' for cmd in self.host.calls))

    def test_concurrent_same_version_does_not_hide_late_compose_drift(self):
        def preflight(_plan):
            if self.host.calls:
                self.host.proposed['services']['newapi']['image'] = 'unreviewed:latest'
                return {'decision': 'skip_unchanged'}
            return {'decision': 'ready_for_review'}
        with patch.object(self.host, 'preflight', side_effect=preflight):
            with self.assertRaisesRegex(MODULE.BLOCK, '^candidate_effective_image_changed$'):
                self.run_release(apply=True)
        self.assertFalse(self.host.started)

    def test_apply_recreates_only_the_same_pinned_image_and_verifies_it(self):
        response = self.run_release(apply=True)
        self.assertEqual(response['decision'], 'activated')
        self.assertTrue(self.host.started)
        self.assertEqual([cmd for cmd in self.host.calls if cmd[0] == 'up'], [
            ('up', '-d', '--no-deps', '--no-build', '--pull', 'never', 'newapi'),
        ])
        self.assertEqual(self.host.calls[-1], ('health',))

    def test_candidate_environment_change_stops_before_write(self):
        self.host.proposed['services']['newapi']['environment']['WORKSPACE_AI_ENABLED'] = 'true'
        with self.assertRaisesRegex(MODULE.BLOCK, '^unexpected_compose_change$'):
            self.run_release(apply=True)
        self.assertFalse(self.host.started)

    def test_a_changed_overlay_or_wrong_digest_stops_before_write(self):
        with self.assertRaisesRegex(MODULE.BLOCK, '^unexpected_image_override_content$'):
            self.run_release(apply=True, contents=b'services: {}')
        self.plan['target']['image'] = 'sha256:' + 'e' * 64
        with self.assertRaisesRegex(MODULE.BLOCK, '^staged_artifact_identity_changed$'):
            self.run_release(apply=True)
        self.assertFalse(self.host.started)

    def test_uncertain_postcheck_never_triggers_automatic_recovery(self):
        with patch.object(self.host, 'wait_healthy', side_effect=MODULE.BLOCK('new_runtime_not_verified')):
            with self.assertRaisesRegex(MODULE.BLOCK, '^new_runtime_not_verified$'):
                self.run_release(apply=True)
        self.assertTrue(self.host.started)
        self.assertEqual(sum(cmd[0] == 'up' for cmd in self.host.calls), 1)


if __name__ == '__main__':
    unittest.main()
