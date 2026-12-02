"""从冻结的 pkce.16 准备工作台看图候选，离线复用前端，不发布。"""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path, PureWindowsPath
import shutil
import subprocess
import sys

RELEASE = Path(__file__).resolve().parent
REPO = RELEASE.parents[1]
PREVIOUS = RELEASE.parent / "v0.13.2-pkce.16"
sys.dont_write_bytecode = True
SPEC = importlib.util.spec_from_file_location("pkce16_recipe", PREVIOUS / "release.py")
PKCE16 = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PKCE16)
BASE = PKCE16.BASE


def release_contract():
    """验证锁定的基线和补丁，只用已评审的 Go 文件替换基线清单。"""
    lock = BASE.read_json(RELEASE / "upstream.lock.json")
    if BASE.digest(PREVIOUS / "upstream.lock.json") != lock["base_release_lock_sha256"]:
        raise RuntimeError("workspace_ai_base_lock_changed")
    base_lock, prior, _, original = PKCE16.release_contract()
    if base_lock["application_version"] != lock["base_application_version"]:
        raise RuntimeError("workspace_ai_base_version_mismatch")
    runtime = RELEASE / "Dockerfile.runtime"
    if BASE.digest(runtime) != lock["dockerfile_runtime_sha256"]:
        raise RuntimeError("workspace_ai_runtime_changed")
    label = 'LABEL org.opencontainers.image.version="' + lock["application_version"] + '"'
    version_labels = [line for line in runtime.read_text(encoding="utf-8").splitlines()
                      if line.startswith("LABEL org.opencontainers.image.version=")]
    if version_labels != [label]:
        raise RuntimeError("workspace_ai_runtime_version_mismatch")
    patch = REPO / lock["patch"]["file"]
    if BASE.digest(patch) != lock["patch"]["sha256"]:
        raise RuntimeError("workspace_ai_patch_changed")
    return lock, prior, original, {**original, **lock["changed_source_files"]}


def verify_source(source, expected, prior):
    """Verify all source bytes, using the historical Windows order for its Web identity."""
    actual = PKCE16.PKCE15.PKCE10.file_set(source)
    if actual.keys() != expected.keys() or any(
        (actual[name]["sha256"] if isinstance(value, str) else actual[name]) != value
        for name, value in expected.items()
    ):
        raise RuntimeError("workspace_ai_source_changed")
    PKCE16.PKCE15.PKCE10.PREVIOUS.public_assets(source / "web/dist", prior)
    entries = [
        (name.removeprefix("web/"), info["sha256"])
        for name, info in actual.items()
        if name.startswith("web/") and not name.startswith("web/dist/")
    ]
    # The frozen .14 Web identity was made with pathlib.WindowsPath sorting.
    # Keep that byte-for-byte identity when .17 is prepared on Linux, too.
    entries.sort(key=lambda item: PureWindowsPath(item[0]))
    if hashlib.sha256(json.dumps(entries).encode()).hexdigest() != prior["frontend_source_identity"]:
        raise RuntimeError("workspace_ai_frontend_changed")


def verify(source):
    """验证展开的全部源码文件与未变的前端产物。"""
    lock, prior, _, expected = release_contract()
    verify_source(source, expected, prior)
    return lock, prior


def prepare(base, destination):
    """仅使用可复验的干净 pkce.16 源码，应用后端补丁到全新输出目录。"""
    lock, prior, original, _ = release_contract()
    verify_source(base, original, prior)
    destination.mkdir(parents=True, exist_ok=False)
    source = destination / "source"
    for name in original:
        target = source / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(base / name, target)
    env = {**os.environ, "GIT_CEILING_DIRECTORIES": str(destination.resolve())}
    command = ["git", "-c", "core.autocrlf=false", "apply"]
    patch = str(REPO / lock["patch"]["file"])
    subprocess.run([*command, "--check", patch], cwd=source, env=env, check=True, timeout=30)
    subprocess.run([*command, patch], cwd=source, env=env, check=True, timeout=30)
    verify(source)
    return source


def build(source, cache, output):
    """离线编译 Linux amd64，核对实际嵌入的冻结前端文件，不启动服务。"""
    lock, prior = verify(source)
    env = BASE.cache_environment(cache)
    go = shutil.which("go")
    version = (
        subprocess.check_output([go, "env", "GOVERSION"], env=env, text=True, timeout=30).strip()
        if go else None
    )
    if version != "go" + prior["go_version"]:
        raise RuntimeError("existing_locked_go_required")
    env.update(GOOS="linux", GOARCH="amd64", CGO_ENABLED="0", GOEXPERIMENT="greenteagc", GOSUMDB="off")
    output.mkdir(parents=True, exist_ok=False)
    binary = output / "new-api-linux-amd64"
    subprocess.run(
        [go, "build", "-mod=readonly", "-buildvcs=false",
         "-ldflags", "-s -w -X github.com/QuantumNous/new-api/common.Version=" + lock["application_version"],
         "-o", str(binary), "."],
        cwd=source, env=env, check=True, timeout=1800,
    )
    receipt = {
        "application_version": lock["application_version"], "published": False, "go_build_run": True,
        "release_lock_sha256": BASE.digest(RELEASE / "upstream.lock.json"),
        **PKCE16.PKCE15.PKCE10.PREVIOUS.binary_assets(binary, prior),
    }
    BASE.write_json(output / "build-receipt.json", receipt)
    return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prep = commands.add_parser("prepare")
    prep.add_argument("--base-source", type=Path, required=True)
    prep.add_argument("--destination", type=Path, required=True)
    check = commands.add_parser("verify")
    check.add_argument("--source", type=Path, required=True)
    compile_cmd = commands.add_parser("build")
    compile_cmd.add_argument("--source", type=Path, required=True)
    compile_cmd.add_argument("--cache-dir", type=Path, required=True)
    compile_cmd.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "prepare":
        print(prepare(args.base_source.resolve(), args.destination.resolve()))
    elif args.command == "verify":
        lock, _ = verify(args.source.resolve())
        print(json.dumps({"verified": lock["application_version"], "production_ready": False}))
    else:
        print(json.dumps(build(args.source.resolve(), args.cache_dir.resolve(), args.output_dir.resolve())))
