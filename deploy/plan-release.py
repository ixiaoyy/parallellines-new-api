#!/usr/bin/env python3
"""Read-only release preflight for one New API image; never installs or rebuilds."""

import argparse
import json
from pathlib import Path
import re
import subprocess
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener


SOURCE = 'https://github.com/ixiaoyy/parallellines-new-api'
STATUS_URL = 'http://127.0.0.1:13000/api/status'
IMAGE_ID = r'sha256:[a-f0-9]{64}'
HASH = r'[a-f0-9]{64}'
VERSION = r'v0\.13\.2-pkce\.[a-zA-Z0-9.-]{1,112}'
RELEASE_FIELDS = {
    'image': IMAGE_ID, 'binary_sha256': HASH, 'compose_hash': HASH,
    'revision': r'[0-9a-f]{40}', 'version': VERSION, 'runtime_version': VERSION,
}
LABEL = 'org.opencontainers.image.'
TARGET = {
    'project': r'[a-z0-9][a-z0-9_-]{0,62}',
    'data_source': r'/data/(?:[a-zA-Z0-9_-][a-zA-Z0-9_.-]*/)*[a-zA-Z0-9_-][a-zA-Z0-9_.-]*',
}


class Blocked(RuntimeError):
    """Only raise fixed, non-sensitive reason codes."""


def require(condition, reason):
    if not condition:
        raise Blocked(reason)


def match(value, pattern):
    return isinstance(value, str) and bool(re.fullmatch(pattern, value))


def validate_fields(value, fields):
    return (isinstance(value, dict) and set(value) == set(fields)
            and all(match(value[key], pattern) for key, pattern in fields.items()))


def validate_plan(plan):
    require(isinstance(plan, dict) and set(plan) == {'schema', 'scope', 'before', 'target'}
            and type(plan['schema']) is int and plan['schema'] == 1
            and validate_fields(plan['scope'], TARGET)
            and validate_fields(plan['before'], RELEASE_FIELDS)
            and validate_fields(plan['target'], RELEASE_FIELDS), 'invalid_release_plan')
    before, target = plan['before'], plan['target']
    if before['image'] == target['image']:
        require(before == target, 'conflicting_identity_for_one_image')
    else:
        require(before['version'] != target['version']
                and before['binary_sha256'] != target['binary_sha256'],
                'candidate_requires_distinct_version_and_binary')


def docker(*args):
    try:
        result = subprocess.run(
            ['docker', *args], capture_output=True, text=True, timeout=15, check=True,
        )
    except (OSError, subprocess.SubprocessError, UnicodeError):
        raise Blocked('docker_evidence_unavailable') from None
    return result.stdout.strip()


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise Blocked('loopback_health_redirected')


def status_version():
    with build_opener(ProxyHandler({}), NoRedirect()).open(STATUS_URL, timeout=5) as response:
        data = response.read(1024 * 1024 + 1)
        require(len(data) <= 1024 * 1024, 'loopback_health_response_too_large')
        result = json.loads(data)
        require(result.get('success') is True, 'loopback_health_failed')
        return result['data'].get('version')


def image_info(run, image):
    template = ('[{{json .Id}},{{json (index .Config.Labels "' + LABEL + 'source")}},'
                '{{json (index .Config.Labels "' + LABEL + 'version")}},'
                '{{json (index .Config.Labels "' + LABEL + 'revision")}}]')
    return json.loads(run('image', 'inspect', '--format', template, image))


def verify_image(run, reference):
    require(image_info(run, reference['image'])
            == [reference['image'], SOURCE, reference['version'], reference['revision']],
            'image_label_or_identity_mismatch')


def live_instance(run, scope):
    cid = run('ps', '-q', '--no-trunc',
              '--filter', 'label=com.docker.compose.project=' + scope['project'],
              '--filter', 'label=com.docker.compose.service=newapi')
    require(match(cid, HASH), 'newapi_running_instance_not_unique')
    template = ('[{{json .State.Running}},{{json .Image}},'
                '{{json (index .Config.Labels "com.docker.compose.config-hash")}},'
                '{{json .Mounts}},{{json .HostConfig.PortBindings}}]')
    running, image, compose_hash, mounts, ports = json.loads(
        run('inspect', '--format', template, cid))
    require(running is True and match(image, IMAGE_ID) and match(compose_hash, HASH),
            'invalid_live_container_identity')
    require([mount['Source'] for mount in mounts if mount['Destination'] == '/data']
            == [scope['data_source']], 'data_mount_changed')
    require(ports == {'3000/tcp': [{'HostIp': '127.0.0.1', 'HostPort': '13000'}]},
            'loopback_binding_changed')
    return cid, image, compose_hash


def check(plan, run=docker, health=status_version):
    validate_plan(plan)
    current = live_instance(run, plan['scope'])
    cid, image, compose_hash = current
    before, target = plan['before'], plan['target']
    identical = image == target['image']
    expected = target if identical else before
    require(image == expected['image'] and compose_hash == expected['compose_hash'],
            'running_release_drift')
    verify_image(run, expected)
    require(run('exec', cid, 'sha256sum', '/new-api')
            == expected['binary_sha256'] + '  /new-api', 'running_binary_mismatch')
    require(health() == expected['runtime_version'], 'loopback_version_mismatch')
    if not identical:
        verify_image(run, target)
    require(live_instance(run, plan['scope']) == current, 'runtime_changed_during_check')
    return {
        'verified': True, 'decision': 'skip_unchanged' if identical else 'ready_for_review',
        'writes': False, 'live_version': expected['version'], 'live_revision': expected['revision'],
        'target_version': target['version'], 'target_revision': target['revision'],
        'target_image': target['image'],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('plan', type=Path, help='Privately approved immutable release manifest')
    args = parser.parse_args()
    try:
        with args.plan.open('rb') as stream:
            data = stream.read(8193)
        require(len(data) <= 8192, 'invalid_release_plan')
        print(json.dumps(check(json.loads(data)), sort_keys=True))
        return 0
    except (Blocked, OSError, ValueError, KeyError, AttributeError, TypeError) as error:
        code = str(error) if isinstance(error, Blocked) else 'release_evidence_invalid_or_unavailable'
        print(json.dumps({'verified': False, 'decision': 'blocked', 'reason': code, 'writes': False}))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
