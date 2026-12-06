import unittest
from types import SimpleNamespace
from unittest.mock import patch

import licensing


class LicensingActivationTest(unittest.TestCase):
    def test_one_code_saves_license_and_ai_access_tokens(self):
        fake_config = SimpleNamespace(
            license={"device_id": "device-1234567890abcdef"},
            _data={"api_mode": "personal"},
            save=lambda: None,
        )
        response = {
            "valid": True,
            "license_token": "license-token",
            "access_token": "access-token",
            "requests_used": 0,
            "request_limit": 1000,
            "message": "激活成功",
        }
        with patch.object(licensing, "config", fake_config), patch.object(
            licensing, "_post", return_value=(response, "")
        ):
            result = licensing.activate("FACE-AAAA-BBBB-CCCC-DDDD")

        self.assertTrue(result.ok)
        self.assertEqual(fake_config.license["token"], "license-token")
        self.assertEqual(fake_config.license["api_access_token"], "access-token")
        self.assertEqual(fake_config._data["api_mode"], "platform")

    def test_verify_saved_license_preserves_personal_api_mode(self):
        fake_config = SimpleNamespace(
            license={
                "device_id": "device-1234567890abcdef",
                "token": "saved-license-token",
            },
            _data={"api_mode": "personal"},
            save=lambda: None,
        )
        response = {
            "valid": True,
            "access_token": "refreshed-access-token",
            "message": "有效",
        }
        with patch.object(licensing, "config", fake_config), patch.object(
            licensing, "_post", return_value=(response, "")
        ):
            result = licensing.verify_saved_license()

        self.assertTrue(result.ok)
        self.assertEqual(fake_config.license["api_access_token"], "refreshed-access-token")
        self.assertEqual(fake_config._data["api_mode"], "personal")

    def test_verify_saved_license_preserves_platform_api_mode(self):
        fake_config = SimpleNamespace(
            license={
                "device_id": "device-1234567890abcdef",
                "token": "saved-license-token",
            },
            _data={"api_mode": "platform"},
            save=lambda: None,
        )
        response = {
            "valid": True,
            "access_token": "refreshed-access-token",
            "message": "有效",
        }
        with patch.object(licensing, "config", fake_config), patch.object(
            licensing, "_post", return_value=(response, "")
        ):
            result = licensing.verify_saved_license()

        self.assertTrue(result.ok)
        self.assertEqual(fake_config._data["api_mode"], "platform")


if __name__ == "__main__":
    unittest.main()
