#!/usr/bin/env python3
"""Guarded image-only release invoked by the existing New API Compose operator."""

import argparse
from contextlib import contextmanager
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import time


ROOT = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location('release_preflight', ROOT / 'plan-release.py')
PREFLIGHT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PREFLIGHT)
BLOCK = PREFLIGHT.Blocked
require = PREFLIGHT.require
PIN = r'[a-z0-9][a-z0-9./:_-]{0,199}@sha256:[a-f0-9]{64}'
CI_IMAGE_REPOSITORY = 'ghcr.io/ixiaoyy/parallellines-new-api'
CI_RECEIPT_FIELDS = {
    'version': PREFLIGHT.VERSION, 'revision': r'[a-f0-9]{40}',
    'image': PREFLIGHT.IMAGE_ID, 'manifest': PREFLIGHT.IMAGE_ID,
    'archive_sha256': PREFLIGHT.HASH, 'binary_sha256': PREFLIGHT.HASH, 'source_sha256': PREFLIGHT.HASH,
}


def read_small(path, limit=8192):
    with path.open('rb') as stream:
        data = stream.read(limit + 1)
    require(len(data) <= limit, 'release_input_too_large')
    return data


def overlay(reference):
    require(PREFLIGHT.match(reference, PIN), 'digest_pinned_image_required')
    return f'services:\n  newapi:\n    image: "{reference}"\n'.encode('ascii')


def verify_ci_receipt(target, reference, payload, expected_receipt_sha, expected_source_sha):
    """CI 投递核对发布包、源码与目标镜像。摘要由调用方从可信发布元数据传入。"""
    require(PREFLIGHT.match(expected_receipt_sha, PREFLIGHT.HASH) and
            PREFLIGHT.match(expected_source_sha, PREFLIGHT.HASH), 'invalid_ci_release_digests')
    require(hashlib.sha256(payload).hexdigest() == expected_receipt_sha, 'ci_build_receipt_changed')
    receipt = json.loads(payload)
    require(PREFLIGHT.validate_fields(receipt, CI_RECEIPT_FIELDS), 'invalid_ci_build_receipt')
    require(receipt['source_sha256'] == expected_source_sha, 'ci_corresponding_source_changed')
    # Registry manifest、OCI 配置与容器运行版本是不同证据；原运行核验仍独立执行。
    require(reference == f"{CI_IMAGE_REPOSITORY}@{receipt['manifest']}" and
            target['image'] in (receipt['image'], receipt['manifest']), 'ci_target_image_changed')
    require(all(target[key] == receipt[key] for key in ('revision', 'version', 'binary_sha256')),
            'ci_target_build_changed')


def verify_models(current, proposed, reference):
    expected = dict(current)
    services = current['services']
    old = services['newapi']
    require(old.get('image') != reference, 'candidate_model_must_change_image')
    expected['services'] = {**services, 'newapi': {**old, 'image': reference}}
    require(proposed == expected, 'unexpected_compose_change')


def config_hash(value):
    result = re.fullmatch(r'newapi\s+([a-f0-9]{64})', value)
    require(result is not None, 'invalid_compose_hash')
    return result[1]


class Host:
    def __init__(self):
        self.started = False

    def inspect(self, reference):
        return PREFLIGHT.docker('image', 'inspect', '--format', '{{.Id}}', reference)

    def preflight(self, plan):
        return PREFLIGHT.check(plan)

    def compose(self, files, *args):
        env = {**os.environ, 'COMPOSE_FILE': files}
        try:
            result = subprocess.run(
                ['sh', str(ROOT / 'compose-new-api.sh'), *args], env=env, capture_output=True,
                text=True, check=True, timeout=120 if args[0] == 'up' else 35,
            )
        except (OSError, UnicodeError, subprocess.SubprocessError):
            raise BLOCK('compose_operation_failed:' + args[0]) from None
        return result.stdout.strip()

    def wait_healthy(self, plan):
        for _ in range(15):
            try:
                verified = self.preflight(plan)
                if verified['decision'] == 'skip_unchanged':
                    return verified
            except (BLOCK, ValueError, TypeError, OSError):
                pass
            time.sleep(2)
        raise BLOCK('new_runtime_not_verified')


@contextmanager
def release_lock():
    """One entry at a time; never bypass the operator's existing deployment window."""
    import fcntl

    directory = Path('.deployment')
    require(directory.is_dir() and not directory.is_symlink(), 'deployment_directory_required')
    handle = os.open(directory / 'newapi-image-release.lock',
                     os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(handle, 'r+') as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise BLOCK('release_lock_busy') from None
        yield


def verify_compose(host, plan, current_files, composed, reference):
    for chain, identity in ((current_files, plan['before']), (composed, plan['target'])):
        require(config_hash(host.compose(chain, 'config', '--hash', 'newapi'))
                == identity['compose_hash'], 'effective_compose_hash_changed')
    before = json.loads(host.compose(current_files, 'config', '--format', 'json'))
    after = json.loads(host.compose(composed, 'config', '--format', 'json'))
    require(before.get('name') == plan['scope']['project'], 'wrong_compose_project')
    verify_models(before, after, reference)


def verify_target_compose(host, plan, composed, reference):
    require(config_hash(host.compose(composed, 'config', '--hash', 'newapi'))
            == plan['target']['compose_hash'], 'effective_compose_hash_changed')
    effective = json.loads(host.compose(composed, 'config', '--format', 'json'))
    require(effective.get('name') == plan['scope']['project']
            and effective['services']['newapi']['image'] == reference,
            'candidate_effective_image_changed')


def guarded_release(plan, current_files, override_path, reference, apply, host):
    decision = host.preflight(plan)
    require(decision['decision'] in {'ready_for_review', 'skip_unchanged'},
            'unexpected_preflight_decision')
    require(current_files and all(Path(part).is_absolute() for part in current_files.split(':')),
            'explicit_absolute_compose_chain_required')
    require(override_path.is_absolute() and override_path.is_file() and not override_path.is_symlink()
            and ':' not in str(override_path), 'invalid_image_override')
    expected = overlay(reference)
    require(read_small(override_path) == expected, 'unexpected_image_override_content')
    has_overlay = str(override_path) in current_files.split(':')
    composed = current_files if has_overlay else current_files + ':' + str(override_path)
    require(host.inspect(reference) == plan['target']['image'], 'staged_artifact_identity_changed')
    if decision['decision'] == 'skip_unchanged':
        # The container already matches. Still refuse an explicitly provided
        # recipe if the next Compose run would pick a different target.
        verify_target_compose(host, plan, composed, reference)
        return {**decision, 'activated': False}
    require(not has_overlay, 'current_compose_chain_is_not_the_baseline')
    verify_compose(host, plan, current_files, composed, reference)
    if not apply:
        return {**decision, 'decision': 'ready_image_only', 'activated': False}
    latest = host.preflight(plan)
    require(read_small(override_path) == expected
            and host.inspect(reference) == plan['target']['image'],
            'release_preimage_changed')
    if latest['decision'] == 'skip_unchanged':
        verify_target_compose(host, plan, composed, reference)
        return {**latest, 'activated': False}
    require(latest['decision'] == 'ready_for_review', 'release_preimage_changed')
    verify_compose(host, plan, current_files, composed, reference)
    # Do not auto-roll back across a possible schema change. The caller must
    # inspect the live release before retrying an uncertain switch.
    host.started = True
    host.compose(composed, 'up', '-d', '--no-deps', '--no-build', '--pull', 'never', 'newapi')
    verified = host.wait_healthy(plan)
    return {**verified, 'decision': 'activated', 'activated': True, 'writes': True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('plan', type=Path)
    parser.add_argument('--image-override', type=Path)
    parser.add_argument('--image-ref', help='Exact locally staged repository@sha256:digest')
    parser.add_argument('--ci-build-receipt', type=Path, help='Verified GitHub producer build.json')
    parser.add_argument('--ci-receipt-sha256', help='Trusted published digest for build.json')
    parser.add_argument('--ci-source-sha256', help='Trusted published digest for the corresponding source archive')
    parser.add_argument('--apply', action='store_true', help='Activate after all prechecks')
    args = parser.parse_args()
    if bool(args.image_override) != bool(args.image_ref) or (args.apply and not args.image_override):
        parser.error('pass both image identity and overlay for verification or activation')
    ci_inputs = (args.ci_build_receipt, args.ci_receipt_sha256, args.ci_source_sha256)
    if any(value is not None for value in ci_inputs) and not (all(ci_inputs) and args.image_ref):
        parser.error('CI delivery requires the image and all three CI receipt inputs')
    host = Host()
    try:
        plan = json.loads(read_small(args.plan))
        if args.ci_build_receipt:
            verify_ci_receipt(plan['target'], args.image_ref, read_small(args.ci_build_receipt),
                              args.ci_receipt_sha256, args.ci_source_sha256)
        if args.image_override:
            require(os.environ.get('COMPOSE_PATH_SEPARATOR', ':') == ':',
                    'explicit_absolute_compose_chain_required')
            arguments = (plan, os.environ.get('COMPOSE_FILE'), args.image_override, args.image_ref)
            if args.apply and host.preflight(plan)['decision'] != 'skip_unchanged':
                with release_lock():
                    result = guarded_release(*arguments, True, host)
            else:
                result = guarded_release(*arguments, False, host)
        else:
            result = host.preflight(plan)
        print(json.dumps(result, sort_keys=True))
        return 0
    except (BLOCK, OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        code = str(error) if isinstance(error, BLOCK) else 'release_evidence_invalid_or_unavailable'
        print(json.dumps({'verified': False, 'decision': 'blocked', 'reason': code,
                          'partial_or_uncertain': host.started}))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
