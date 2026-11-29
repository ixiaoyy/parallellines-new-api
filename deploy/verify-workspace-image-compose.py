"""核对官方 New API 的 pkce.14 → pkce.16 image-only 候选，不切服务。"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from urllib.request import ProxyHandler, build_opener


STACK = Path("/opt/pl-official-candidate-20261030")
PROJECT = STACK.name
RELEASES = Path("/data/deployment")
BASE_FILES = (
    STACK / "compose.yaml",
    RELEASES / "parallellines-flux-pkce11/newapi/compose.flux-pkce11.override.yaml",
    RELEASES / "parallellines-flux-one-click-20261119/newapi/compose.flux-pkce12.override.yaml",
    RELEASES / "parallellines-flux-room-model-20261119/newapi/compose.flux-pkce13.override.yaml",
    RELEASES / "parallellines-tavern-sakana-20261119/newapi/compose.sakana-pkce14.override.yaml",
    RELEASES / ("parallellines-tavern-sakana-20261119/newapi/private/traffic-analytics-20261126/"
                "traffic-analytics-api.overlay.yaml"),
)
IMAGE_ID = re.compile(r"sha256:[a-f0-9]{64}\Z")
REVISION = re.compile(r"[0-9a-f]{40}\Z")
TRAFFIC = "https://pingxingxian.space/traffic-collector.v1.js"
DATA = "/data/candidates/pl-official-candidate-20261030/newapi"
TARGET = "parallellines-newapi:v0.13.2-pkce.16"


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def docker(*argv, timeout=25):
    """禁止回显解析后的 Compose 或原始错误，它们可能包含既有私有环境值。"""
    result = subprocess.run(
        ["docker", *argv], cwd=STACK, capture_output=True, text=True, timeout=timeout,
    )
    require(result.returncode == 0, "docker_command_failed:" + argv[0])
    return result.stdout


def live_scope(container_id=None):
    """只读取运行身份、挂载、端口和网络，不查询 Config.Env 或业务数据。"""
    cid = container_id or docker(
        "ps", "-q", "--no-trunc", "--filter", f"label=com.docker.compose.project={PROJECT}",
        "--filter", "label=com.docker.compose.service=newapi",
    ).strip()
    require(bool(re.fullmatch(r"[a-f0-9]{64}", cid)), "newapi_running_instance_not_unique")
    template = (
        '{"running":{{json .State.Running}},"image":{{json .Image}},'
        '"workdir":{{json (index .Config.Labels "com.docker.compose.project.working_dir")}},'
        '"files":{{json (index .Config.Labels "com.docker.compose.project.config_files")}},'
        '"mounts":{{json .Mounts}},"ports":{{json .HostConfig.PortBindings}},'
        '"networks":{{json .NetworkSettings.Networks}}}'
    )
    current = json.loads(docker("inspect", "--format", template, cid))
    require(current["running"] and current["workdir"] == str(STACK), "wrong_running_stack")
    require(current["files"] == ",".join(map(str, BASE_FILES)), "runtime_compose_chain_changed")
    require(
        [m["Source"] for m in current["mounts"] if m["Destination"] == "/data"] == [DATA],
        "newapi_data_mount_changed",
    )
    require(
        current["ports"] == {"3000/tcp": [{"HostIp": "127.0.0.1", "HostPort": "13000"}]},
        "newapi_loopback_binding_changed",
    )
    require(set(current["networks"]) == {PROJECT + "_default"}, "newapi_network_changed")
    require(IMAGE_ID.fullmatch(current["image"]), "invalid_running_image")
    return cid, current["image"]


def image_override(target=TARGET):
    """候选本阶段只换镜像并显式禁用工作台 AI，不挂私网、不切 UI。"""
    require(target == TARGET, "unexpected_candidate_tag")
    return (
        f"services:\n  newapi:\n    image: {target}\n    pull_policy: never\n"
        '    environment:\n      WORKSPACE_AI_ENABLED: "false"\n'
    )


def compose_model(files):
    argv = ["compose", "--project-directory", str(STACK), "--project-name", PROJECT]
    for path in files:
        argv += ["-f", str(path)]
    docker(*argv, "config", "--quiet")
    # 比对插值前的引用关系，不读取输出中的实际凭据。
    return json.loads(docker(*argv, "config", "--format", "json", "--no-interpolate", "--no-env-resolution"))


def verify_models(base, candidate):
    """只允许镜像标识、禁止拉取及关闭 AI；保留其余服务、字段和环境引用。"""
    old = base["services"]["newapi"]
    env = old["environment"]
    require(
        env.get("UMAMI_SCRIPT_URL") == TRAFFIC
        and env.get("UMAMI_WEBSITE_ID") in {"api", "${API_TRAFFIC_SITE_ID:-}"},
        "traffic_overlay_missing",
    )
    require(env.get("WORKSPACE_AI_ENABLED", "false") != "true", "workspace_ai_already_enabled")
    proposed = dict(old, image=TARGET, pull_policy="never")
    proposed["environment"] = {**env, "WORKSPACE_AI_ENABLED": "false"}
    require(
        candidate == {**base, "services": {**base["services"], "newapi": proposed}},
        "unexpected_effective_compose_delta",
    )


def check_release(expected, revision):
    require(IMAGE_ID.fullmatch(expected) and REVISION.fullmatch(revision), "invalid_release_identity")
    cid, old = live_scope()
    require(old == expected, "running_preimage_changed")
    with build_opener(ProxyHandler({})).open("http://127.0.0.1:13000/api/status", timeout=5) as response:
        status = json.loads(response.read(1024 * 1024))
    require(status["data"]["version"] == "v0.13.2-pkce.14", "baseline_version_changed")
    require(docker("image", "inspect", "--format", "{{.Id}}", old).strip() == old,
            "rollback_image_unavailable")
    label = ('[{{json .Id}},{{json (index .Config.Labels "org.opencontainers.image.version")}},'
             '{{json (index .Config.Labels "org.opencontainers.image.revision")}}]')
    new, version, source = json.loads(docker("image", "inspect", "--format", label, TARGET))
    require(
        IMAGE_ID.fullmatch(new) and new != old and version == "v0.13.2-pkce.16" and source == revision,
        "candidate_image_provenance_mismatch",
    )
    require(
        os.environ.get("API_TRAFFIC_SITE_ID") == "api"
        and all(name in os.environ for name in (
            "FLUX_RELEASE_ISSUER", "FLUX_RELEASE_BOT", "FLUX_SAKANA_BOT_BEARER",
        )),
        "run_from_existing_official_credential_entry",
    )
    before = [hashlib.sha256(file.read_bytes()).hexdigest() for file in BASE_FILES]
    with tempfile.TemporaryDirectory(prefix="pl-workspace-image-") as tmp:
        override = Path(tmp) / "image-only.yaml"
        override.write_text(image_override(), encoding="utf8", newline="\n")
        verify_models(compose_model(BASE_FILES), compose_model((*BASE_FILES, override)))
    require(
        live_scope() == (cid, old) and before == [
            hashlib.sha256(file.read_bytes()).hexdigest() for file in BASE_FILES
        ],
        "compose_preimage_changed_during_check",
    )
    return {"verified": True, "changed_services": ["newapi"], "workspace_ai_enabled": False,
            "old_image": old, "candidate_image": new, "baseline_overlays": len(BASE_FILES)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expected-image")
    parser.add_argument("--source-revision")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--render", action="store_true")
    mode.add_argument("--inspect", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        if args.render:
            print(image_override(), end="")
        elif args.inspect:
            _, image = live_scope()
            can_restore = docker("image", "inspect", "--format", "{{.Id}}", image).strip() == image
            print(json.dumps({"verified": True, "old_image": image, "rollback_image": can_restore,
                              "baseline_overlays": len(BASE_FILES)}))
        else:
            if not args.expected_image or not args.source_revision:
                parser.error("--expected-image and --source-revision are required")
            print(json.dumps(check_release(args.expected_image, args.source_revision)))
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as error:
        reason = str(error) if type(error) is ValueError else "unable_to_verify_candidate"
        print(json.dumps({"verified": False, "reason": reason}))
        raise SystemExit(1)
