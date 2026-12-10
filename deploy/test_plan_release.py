"""Test the read-only release contract without Docker or any network."""

import copy
import importlib.util
import json
from pathlib import Path
import unittest


SPEC = importlib.util.spec_from_file_location('new_api_release_plan', Path(__file__).with_name('plan-release.py'))
PLAN = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PLAN)


def release(n):
    return dict(image='sha256:' + str(n) * 64, binary_sha256=str(n + 2) * 64,
                compose_hash=str(n + 4) * 64, revision=str(n) * 40,
                version=f'v0.13.2-pkce.{n}', runtime_version=f'v0.13.2-pkce.{n}')


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.plan = dict(schema=1, scope={'project': 'test-gateway', 'data_source': '/data/gateway'},
                         before=release(1), target=release(2))
        self.live = self.plan['before']
        self.calls = []
        self.ports = {'3000/tcp': [{'HostIp': '127.0.0.1', 'HostPort': '13000'}]}
        self.mounts = [{'Source': '/data/gateway', 'Destination': '/data'}]
        self.ids = {'sha256:' + str(i) * 64: release(i) for i in (1, 2)}

    def docker(self, *args):
        self.calls.append(args)
        if args[0] == 'ps':
            return 'a' * 64
        if args[0] == 'inspect':
            return json.dumps([True, self.live['image'], self.live['compose_hash'],
                               self.mounts, self.ports])
        if args[:2] == ('image', 'inspect'):
            value = self.ids[args[-1]]
            return json.dumps([value['image'], PLAN.SOURCE, value['version'], value['revision']])
        if args[0] == 'exec':
            self.assertEqual(args[2:], ('sha256sum', '/new-api'))
            return self.live['binary_sha256'] + '  /new-api'
        self.fail(f'unexpected Docker operation {args[0]}')

    def check(self):
        return PLAN.check(self.plan, self.docker, lambda: self.live['runtime_version'])

    def test_new_candidate_requires_review_not_a_restart(self):
        self.assertEqual(self.check()['decision'], 'ready_for_review')
        self.assertEqual({call[0] for call in self.calls}, {'ps', 'inspect', 'image', 'exec'})
        self.assertIn(self.plan['target']['image'], [call[-1] for call in self.calls])

    def test_exact_running_candidate_skips_old_image_and_all_writes(self):
        self.live = self.plan['target']
        del self.ids[self.plan['before']['image']]
        result = self.check()
        self.assertEqual(result['decision'], 'skip_unchanged')
        self.assertIs(result['writes'], False)
        self.assertNotIn(self.plan['before']['image'], [call[-1] for call in self.calls])

    def test_equal_version_tag_is_not_evidence_of_same_binary(self):
        self.live = {**self.plan['target'], 'binary_sha256': '9' * 64}
        with self.assertRaisesRegex(PLAN.Blocked, '^running_binary_mismatch$'):
            self.check()

    def test_running_unapproved_compose_cannot_skip(self):
        self.live = {**self.plan['target'], 'compose_hash': '9' * 64}
        with self.assertRaisesRegex(PLAN.Blocked, '^running_release_drift$'):
            self.check()

    def test_stale_candidate_label_refused(self):
        self.ids[self.plan['target']['image']]['revision'] = '9' * 40
        with self.assertRaisesRegex(PLAN.Blocked, '^image_label_or_identity_mismatch$'):
            self.check()

    def test_binary_reported_version_can_be_pinned_separately_from_image_label(self):
        self.live['runtime_version'] = 'v0.13.2-pkce.1-runtime'
        self.assertEqual(self.check()['decision'], 'ready_for_review')
        with self.assertRaisesRegex(PLAN.Blocked, '^loopback_version_mismatch$'):
            PLAN.check(self.plan, self.docker, lambda: self.live['version'])

    def test_wrong_mount_or_public_port_refused(self):
        self.mounts[0]['Source'] = '/data/other'
        with self.assertRaisesRegex(PLAN.Blocked, '^data_mount_changed$'):
            self.check()
        self.mounts[0]['Source'] = '/data/gateway'
        self.ports['3000/tcp'][0]['HostIp'] = '0.0.0.0'
        with self.assertRaisesRegex(PLAN.Blocked, '^loopback_binding_changed$'):
            self.check()

    def test_unreviewed_manifest_fields_refused_before_docker(self):
        self.plan['scope']['environment'] = {}
        with self.assertRaisesRegex(PLAN.Blocked, '^invalid_release_plan$'):
            self.check()
        self.assertEqual(self.calls, [])

    def test_live_change_between_inspections_refused(self):
        new = copy.copy(self.plan['target'])

        def health():
            previous = self.live['runtime_version']
            self.live = new
            return previous

        with self.assertRaisesRegex(PLAN.Blocked, '^runtime_changed_during_check$'):
            PLAN.check(self.plan, self.docker, health)


if __name__ == '__main__':
    unittest.main()
