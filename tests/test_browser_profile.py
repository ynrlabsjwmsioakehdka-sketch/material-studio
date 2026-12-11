"""Browser profile durability: logins must survive Windows temp cleanup."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from core.browser import default_browser_profile


class BrowserProfileTests(unittest.TestCase):
    def test_override_env_wins(self):
        with TemporaryDirectory() as root:
            with patch.dict('os.environ', {'DOWNLOADER_BROWSER_PROFILE': root}):
                self.assertEqual(default_browser_profile(), Path(root))

    def test_profile_survives_across_calls_and_migrates_legacy_login(self):
        with TemporaryDirectory() as fake_local, TemporaryDirectory() as fake_temp:
            legacy = Path(fake_temp) / 'material-downloader' / 'browser-profile'
            (legacy / 'Default').mkdir(parents=True)
            (legacy / 'Default' / 'Cookies').write_bytes(b'login-state')
            env = {'DOWNLOADER_BROWSER_PROFILE': '', 'LOCALAPPDATA': fake_local}
            with patch.dict('os.environ', env), \
                 patch('tempfile.gettempdir', return_value=fake_temp):
                profile = default_browser_profile()
            self.assertEqual(profile, Path(fake_local) / 'material-downloader' / 'browser-profile')
            self.assertTrue((profile / 'Default' / 'Cookies').exists())
            # The temp copy is gone, so cleanup tools cannot take the login.
            self.assertFalse(legacy.exists())
            with patch.dict('os.environ', env), \
                 patch('tempfile.gettempdir', return_value=fake_temp):
                self.assertEqual(default_browser_profile(), profile)

    def test_unwritable_durable_location_falls_back_to_temp(self):
        with TemporaryDirectory() as fake_temp:
            blocked = Path(fake_temp) / 'not-a-dir'
            blocked.write_bytes(b'file blocks mkdir')
            env = {'DOWNLOADER_BROWSER_PROFILE': '', 'LOCALAPPDATA': str(blocked)}
            with patch.dict('os.environ', env), \
                 patch('tempfile.gettempdir', return_value=fake_temp):
                profile = default_browser_profile()
            self.assertEqual(profile, Path(fake_temp) / 'material-downloader' / 'browser-profile')
            profile.mkdir(parents=True, exist_ok=True)


if __name__ == '__main__':
    unittest.main()
