import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name("export-chat-model-policy.py")


class ChatModelPolicyTest(unittest.TestCase):
    def run_export(self, source: str, default: str) -> subprocess.CompletedProcess[str]:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "model").mkdir()
            (root / "model" / "oauth_relay.go").write_bytes(source.encode())
            return subprocess.run(
                [sys.executable, str(SCRIPT), "--source-dir", str(root), "--chat-default", default],
                text=True,
                capture_output=True,
                check=False,
            )

    def test_renamed_or_removed_model_follows_source_without_second_list(self):
        for models, default in (("platform-a,platform-b", "platform-b"), ("platform-v2", "platform-v2")):
            with self.subTest(models=models):
                result = self.run_export(f'const OAuthRelayModelLimits = "{models}"\r\n', default)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout), {
                    "kind": "pingx.platform-chat-oauth.v1",
                    "relayBase": "https://api.pingxingxian.space/oauth-relay/v1",
                    "models": models.split(","),
                    "defaultModel": default,
                })

    def test_removed_default_fails_without_partial_policy(self):
        result = self.run_export('const OAuthRelayModelLimits = "platform-new"\n', "platform-old")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertIn("default", result.stderr)

    def test_malformed_or_ambiguous_source_fails_closed(self):
        for declaration in (
            '// const OAuthRelayModelLimits = "platform-a"',
            'const OAuthRelayModelLimits = "platform-a,platform-a"',
            'const OAuthRelayModelLimits = "platform-a,../../other"',
            'const OAuthRelayModelLimits = "platform-a"\nconst OAuthRelayModelLimits = "platform-b"',
            'const OAuthRelayModelLimits = GetRelayModelLimits()',
        ):
            with self.subTest(declaration=declaration):
                result = self.run_export(declaration, "platform-a")
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main()
