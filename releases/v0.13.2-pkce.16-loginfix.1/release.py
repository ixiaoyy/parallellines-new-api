"""Build an isolated login-only candidate from the verified .16 source contract."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import shutil
import subprocess
import sys
import tarfile
import tempfile

sys.dont_write_bytecode = True
RELEASE = Path(__file__).resolve().parent
REPO = RELEASE.parents[1]
TAG = "v0.13.2-pkce.16-loginfix.1"
BASE_RELEASE = RELEASE.parent / "v0.13.2-pkce.16"
BASE_LOCK_SHA = "801d3e86a5d7839e419cefa95ec12fe8061045137637964f7183a34568aad75a"
SOURCE_ARCHIVE_SHA = "dc50da88a4f396134332931aaf8712258cc24b30a6e6f1c738a4566cc6196564"
VISION_PATCH = "patches/new-api-v0.13.2-pkce17-workspace-vision.patch"
LOGIN_PATCH = REPO / "patches/new-api-unified-console-stable-refresh.patch"
LOGIN_PATCH_SHA = "a20e59b6469c33d55ab70fb7924047cd62cfeb1aa9df3ba029a858411c0bbffb"
BOUNDARY = "web/src/components/auth/MainUnifiedBoundary.jsx"
BOUNDARY_SHA = "c1fdab665f1d57aa4cfe4f96e24dc9bcffb38d78334e3b4903bfd6650faeee34"
SPEC = importlib.util.spec_from_file_location("pkce16_recipe", BASE_RELEASE / "release.py")
PKCE16 = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PKCE16)
BASE = PKCE16.BASE
PKCE10 = PKCE16.PKCE15.PKCE10


def command(args, *, cwd=None, env=None, timeout=1800):
    subprocess.run([str(x) for x in args], cwd=cwd, env=env, timeout=timeout, check=True)


def expect(value, message):
    if not value:
        raise RuntimeError(message)


def contract():
    expect(BASE.digest(BASE_RELEASE / "upstream.lock.json") == BASE_LOCK_SHA, "loginfix .16 release lock changed")
    expect(BASE.digest(LOGIN_PATCH) == LOGIN_PATCH_SHA, "loginfix patch changed")
    lock, prior, _, expected = PKCE16.release_contract()
    expect(lock["application_version"] == "v0.13.2-pkce.16", "loginfix base version changed")
    return prior, expected


def web_identity(entries):
    items = [(name.removeprefix("web/"), info["sha256"]) for name, info in entries.items()
             if name.startswith("web/") and not name.startswith("web/dist/")]
    items.sort(key=lambda item: PureWindowsPath(item[0]))
    return hashlib.sha256(json.dumps(items).encode()).hexdigest()


def verify(source, *, patched, frontend=None):
    prior, expected = contract()
    actual = PKCE10.file_set(source)
    if patched:
        expect(actual[BOUNDARY]["sha256"] == BOUNDARY_SHA, "loginfix component does not match reviewed bytes")
        expected[BOUNDARY] = actual[BOUNDARY]
    if frontend is not None:
        expected = {name: info for name, info in expected.items() if not name.startswith("web/dist/")}
        expected.update({"web/dist/" + name: info for name, info in frontend["files"].items()})
    expect(actual.keys() == expected.keys() and all(
        (actual[name]["sha256"] if isinstance(value, str) else actual[name]) == value
        for name, value in expected.items()
    ), "loginfix source differs from reviewed .16 + one component + public frontend")
    if not patched:
        expect(web_identity(actual) == prior["frontend_source_identity"], "loginfix .16 frontend identity changed")
        PKCE10.PREVIOUS.public_assets(source / "web/dist", prior)
    if frontend is not None:
        expect(web_identity(actual) == frontend["source_identity"], "loginfix frontend source identity mismatch")
    return prior, actual


def apply(source, patch, *flags):
    git_env = {**os.environ, "GIT_CEILING_DIRECTORIES": str(source.parent.resolve())}
    args = ["git", "-c", "core.autocrlf=false", "apply", *flags]
    command([*args, "--check", patch], cwd=source, env=git_env, timeout=45)
    command([*args, patch], cwd=source, env=git_env, timeout=45)


def prepare(archive, destination):
    expect(BASE.digest(archive) == SOURCE_ARCHIVE_SHA, "loginfix published carrier archive hash mismatch")
    destination.mkdir(parents=True, exist_ok=False)
    source = destination / "source"
    reverse = destination / "carrier-vision.patch"
    with tarfile.open(archive, "r:gz") as tar:
        names = set()
        for member in tar:
            name = PurePosixPath(member.name)
            if name.parts[:1] != ("source",) and member.name != VISION_PATCH:
                continue
            expect(not name.is_absolute() and ".." not in name.parts and "\\" not in member.name
                   and name not in names and (member.isfile() or member.isdir()), "unsafe published source archive member")
            names.add(name)
            target = reverse if member.name == VISION_PATCH else destination.joinpath(*name.parts)
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with tar.extractfile(member) as stream, target.open("xb") as output:
                    shutil.copyfileobj(stream, output)
    # The .17 archive only transports source. Undo its entire vision patch,
    # then verify every source byte against the independent .16 recipe.
    apply(source, reverse, "--reverse")
    verify(source, patched=False)
    apply(source, LOGIN_PATCH)
    _, actual = verify(source, patched=True)
    BASE.write_json(destination / "prepared-receipt.json", {
        "base_application_version": "v0.13.2-pkce.16", "base_release_lock_sha256": BASE_LOCK_SHA,
        "carrier_archive_sha256": SOURCE_ARCHIVE_SHA, "login_patch_sha256": LOGIN_PATCH_SHA,
        "source_identity": web_identity(actual), "frontend_built": False, "published": False,
    })
    return source


def build(source, output, bun, go):
    prior, actual = verify(source, patched=True)
    expect(subprocess.check_output([bun, "--version"], text=True, timeout=30).strip()
           == prior["bun_version"], "loginfix locked Bun version required")
    go_env = {**os.environ, "GOOS": "linux", "GOARCH": "amd64", "CGO_ENABLED": "0",
              "GOEXPERIMENT": "greenteagc", "GOTOOLCHAIN": "local", "GOWORK": "off",
              "GOPROXY": "off", "GOFLAGS": ""}
    expect(subprocess.check_output([go, "env", "GOVERSION"], env=go_env, text=True, timeout=30).strip()
           == "go" + prior["go_version"], "loginfix locked Go version required")
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO, text=True, timeout=30).strip()
    expect(not subprocess.check_output(["git", "status", "--porcelain"], cwd=REPO, text=True, timeout=30),
           "loginfix requires a clean reviewed recipe checkout")
    output.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="loginfix-build-", dir=output.parent) as scratch:
        scratch = Path(scratch)
        expanded = scratch / "source"
        for name in actual:
            if name.startswith("web/dist/"):
                continue
            target = expanded / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source / name, target)
        web = expanded / "web"
        web_env = {key: value for key, value in os.environ.items() if not key.startswith(("VITE_", "REACT_APP_"))}
        command([bun, "install", "--frozen-lockfile"], cwd=web, env=web_env, timeout=900)
        command([bun, "run", "build"], cwd=web, env=web_env, timeout=900)
        parser_entry = subprocess.check_output(
            ["node", "-p", "require.resolve('@babel/parser')"], cwd=web, text=True, timeout=30
        ).strip()
        manifest = output / "frontend-assets.json"
        command(["node", RELEASE.parent / "v0.13.2-pkce.9/inspect-frontend.mjs", web / "dist",
                 parser_entry, web_identity(actual), manifest], cwd=web, timeout=120)
        # Move dependencies outside the source inventory before manifest verification.
        (web / "node_modules").rename(scratch / "frontend-dependencies")
        frontend = BASE.read_json(manifest)
        _, source_files = verify(expanded, patched=True, frontend=frontend)
        frontend_lock = {"frontend_manifest": str(manifest)}
        PKCE10.PREVIOUS.public_assets(web / "dist", frontend_lock)
        binary = output / "new-api-linux-amd64"
        command([go, "build", "-mod=readonly", "-buildvcs=false", "-ldflags",
                 "-s -w -X github.com/QuantumNous/new-api/common.Version=" + TAG,
                 "-o", binary, "."], cwd=expanded, env=go_env)
        receipt = {
            "application_version": TAG, "source_revision": revision,
            "base_application_version": "v0.13.2-pkce.16", "base_release_lock_sha256": BASE_LOCK_SHA,
            "carrier_archive_sha256": SOURCE_ARCHIVE_SHA, "login_patch_sha256": LOGIN_PATCH_SHA,
            "frontend_manifest_sha256": BASE.digest(manifest), "go_build_run": True, "published": False,
            **PKCE10.PREVIOUS.binary_assets(binary, frontend_lock),
        }
        BASE.write_json(output / "source-files.json", {"files": source_files})
        receipt["source_manifest_sha256"] = BASE.digest(output / "source-files.json")
        BASE.write_json(output / "build-receipt.json", receipt)
        return receipt


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="op", required=True)
    prep = sub.add_parser("prepare")
    prep.add_argument("--carrier-archive", type=Path, required=True)
    prep.add_argument("--destination", type=Path, required=True)
    run = sub.add_parser("build")
    run.add_argument("--source", type=Path, required=True)
    run.add_argument("--output", type=Path, required=True)
    run.add_argument("--bun", default="bun")
    run.add_argument("--go", default="go")
    args = cli.parse_args()
    if args.op == "prepare":
        print(prepare(args.carrier_archive.resolve(), args.destination.resolve()))
    else:
        print(json.dumps(build(args.source.resolve(), args.output.resolve(), args.bun, args.go)))
