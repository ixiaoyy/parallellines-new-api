"""Export Chat's paid model policy from the prepared New API gateway source."""

import argparse
import json
import re
from pathlib import Path

POLICY_KIND = "pingx.platform-chat-oauth.v1"
RELAY_BASE = "https://api.pingxingxian.space/oauth-relay/v1"
MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
CONSTANT = re.compile(r'(?m)^const OAuthRelayModelLimits = "([^"\n]*)"[ \t]*$')
DECLARATION = re.compile(r"(?m)^const[ \t]+OAuthRelayModelLimits\b")
MAX_SOURCE_BYTES = 256 * 1024


def export_policy(source_dir: Path, default_model: str) -> dict[str, str | list[str]]:
    path = source_dir / "model" / "oauth_relay.go"
    with path.open("rb") as handle:
        data = handle.read(MAX_SOURCE_BYTES + 1)
    if len(data) > MAX_SOURCE_BYTES:
        raise ValueError("Gateway OAuth relay source exceeds the policy exporter limit")
    source = data.decode("utf-8").replace("\r\n", "\n")
    matches = CONSTANT.findall(source)
    if len(matches) != 1 or len(DECLARATION.findall(source)) != 1:
        raise ValueError("Expected one literal OAuthRelayModelLimits in prepared gateway source")
    models = matches[0].split(",")
    if not (
        1 <= len(models) <= 32
        and len(models) == len(set(models))
        and all(MODEL_ID.fullmatch(model) for model in models)
    ):
        raise ValueError("Gateway paid relay model IDs are invalid")
    if default_model not in models:
        raise ValueError("Chat default must belong to the gateway paid relay models")
    return {
        "kind": POLICY_KIND,
        "relayBase": RELAY_BASE,
        "models": models,
        "defaultModel": default_model,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--chat-default", required=True)
    args = parser.parse_args()
    try:
        policy = export_policy(args.source_dir, args.chat_default)
    except OSError:
        parser.exit(1, "Could not read the prepared gateway OAuth relay source\n")
    except UnicodeError:
        parser.exit(1, "Prepared gateway OAuth relay source is not UTF-8\n")
    except ValueError as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(policy, separators=(",", ":")))


if __name__ == "__main__":
    main()
