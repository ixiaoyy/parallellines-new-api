import copy
import importlib.util
from pathlib import Path
import unittest


SPEC = importlib.util.spec_from_file_location(
    "workspace_image", Path(__file__).with_name("verify-workspace-image-compose.py"),
)
RELEASE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(RELEASE)


class WorkspaceImageComposeTest(unittest.TestCase):
    def setUp(self):
        self.before = {"services": {
            "newapi": {"image": "fixture-previous", "environment": {
                "TAVERN_FLUX_ISSUER_BEARER": "${FLUX_RELEASE_ISSUER}",
            }, "networks": {"default": {}}, "ports": ["127.0.0.1:13000:3000"]},
            "openwebui": {"image": "fixture-chat"},
        }}
        self.after = copy.deepcopy(self.before)
        self.after["services"]["newapi"].update(image=RELEASE.TARGET, pull_policy="never")
        self.after["services"]["newapi"]["environment"]["WORKSPACE_AI_ENABLED"] = "false"

    def test_accepts_image_only_and_original_references(self):
        RELEASE.verify_models(self.before, self.after)
        self.assertIn('WORKSPACE_AI_ENABLED: "false"', RELEASE.image_override())
        self.assertEqual(len(RELEASE.BASE_FILES), 5)

    def test_rejects_drift_to_role_ports_chat_or_feature_gate(self):
        for key in ("TAVERN_FLUX_ISSUER_BEARER", "WORKSPACE_AI_ENABLED"):
            after = copy.deepcopy(self.after)
            after["services"]["newapi"]["environment"][key] = "different"
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "unexpected_effective"):
                RELEASE.verify_models(self.before, after)
        for section, key in (("openwebui", "image"), ("newapi", "ports")):
            after = copy.deepcopy(self.after)
            after["services"][section][key] = "different"
            with self.subTest(section=section, key=key), self.assertRaisesRegex(ValueError, "unexpected"):
                RELEASE.verify_models(self.before, after)


if __name__ == "__main__":
    unittest.main()
