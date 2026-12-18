"""Verify the release entry's write boundary with simulated Compose and a fake private overlay."""

import copy
import hashlib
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


class CiDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.receipt = {
            'version': 'v0.13.2-pkce.16-test', 'revision': 'a' * 40,
            'binary_sha256': 'b' * 64, 'archive_sha256': 'c' * 64, 'source_sha256': 'd' * 64,
            'image': 'sha256:' + 'e' * 64, 'manifest': 'sha256:' + 'f' * 64,
        }
        self.payload = json.dumps(self.receipt).encode()
        self.digest = hashlib.sha256(self.payload).hexdigest()
        self.target = {key: self.receipt[key] for key in ('version', 'revision', 'binary_sha256', 'image')}
        self.target['runtime_version'] = 'v0.13.2-pkce.16-baseline'
        self.reference = MODULE.CI_IMAGE_REPOSITORY + '@' + self.receipt['manifest']

    def test_ci_package_matches_exact_source_and_image_without_conflating_runtime_version(self):
        for native_image in (self.receipt['image'], self.receipt['manifest']):
            self.target['image'] = native_image
            MODULE.verify_ci_receipt(self.target, self.reference, self.payload, self.digest, 'd' * 64)

    def test_ci_package_rejects_changed_build_receipt_source_or_revision(self):
        for changes, reason in (
            ({'expected_receipt_sha': '0' * 64}, 'ci_build_receipt_changed'),
            ({'expected_source_sha': '0' * 64}, 'ci_corresponding_source_changed'),
            ({'reference': self.reference[:-1] + '0'}, 'ci_target_image_changed'),
            ({'target': {**self.target, 'revision': '0' * 40}}, 'ci_target_build_changed'),
        ):
            args = dict(target=self.target, reference=self.reference, payload=self.payload,
                        expected_receipt_sha=self.digest, expected_source_sha='d' * 64)
            with self.subTest(reason=reason), self.assertRaisesRegex(MODULE.BLOCK, '^' + reason + '$'):
                MODULE.verify_ci_receipt(**(args | changes))


if __name__ == '__main__':
    unittest.main()
