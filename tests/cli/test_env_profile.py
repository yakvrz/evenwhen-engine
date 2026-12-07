"""Profile loading, validation, and env materialization.

The profile is the one place the provider + measurement-model split is declared.
These tests pin the two things that make it trustworthy: it fails loudly on a
malformed/typo'd profile (before any spend), and it materializes to exactly the
EVENWHEN_* env vars the stages read."""
from __future__ import annotations

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from evenwhen.cli import env_profile

_FULL = """
[provider]
api_base_url = "https://api.deepseek.com"
api_key_env = "DEEPSEEK_API_KEY"
env_file = "secrets.env"

[models]
simulated_user = "openai/gpt-5.6-luna"
judge = "openai/gpt-5.6-luna"
"""


class LoadProfileTest(unittest.TestCase):
    def _write(self, tmp: str, text: str, name: str = "profile.toml") -> str:
        path = Path(tmp) / name
        path.write_text(text, encoding="utf-8")
        return str(path)

    def test_full_profile_maps_to_env_vars(self) -> None:
        with TemporaryDirectory() as tmp:
            prof = env_profile.load_profile(self._write(tmp, _FULL))
        self.assertEqual(
            dict(prof.env_overrides),
            {
                "EVENWHEN_API_BASE_URL": "https://api.deepseek.com",
                "EVENWHEN_API_KEY_ENV": "DEEPSEEK_API_KEY",
                "EVENWHEN_SIMULATED_USER_MODEL": "openai/gpt-5.6-luna",
                "EVENWHEN_JUDGE_MODEL": "openai/gpt-5.6-luna",
            },
        )
        # env_file is a preload input, not an environment variable.
        self.assertEqual(prof.env_file, "secrets.env")

    def test_partial_profile_only_maps_present_keys(self) -> None:
        with TemporaryDirectory() as tmp:
            prof = env_profile.load_profile(
                self._write(tmp, '[models]\njudge = "openai/gpt-5.6-luna"\n')
            )
        self.assertEqual(
            dict(prof.env_overrides), {"EVENWHEN_JUDGE_MODEL": "openai/gpt-5.6-luna"}
        )
        self.assertIsNone(prof.env_file)

    def test_json_profile_supported(self) -> None:
        with TemporaryDirectory() as tmp:
            path = self._write(
                tmp, '{"models": {"simulated_user": "m"}}', name="profile.json"
            )
            prof = env_profile.load_profile(path)
        self.assertEqual(dict(prof.env_overrides), {"EVENWHEN_SIMULATED_USER_MODEL": "m"})

    def test_unknown_section_fails(self) -> None:
        with TemporaryDirectory() as tmp:
            with self.assertRaises(env_profile.ProfileError) as cm:
                env_profile.load_profile(self._write(tmp, "[judges]\nx = 1\n"))
        self.assertIn("unknown section", str(cm.exception))

    def test_unknown_key_fails(self) -> None:
        with TemporaryDirectory() as tmp:
            with self.assertRaises(env_profile.ProfileError) as cm:
                env_profile.load_profile(
                    self._write(tmp, '[models]\nreader = "m"\n')
                )
        self.assertIn("unknown key", str(cm.exception))

    def test_a_profile_names_no_agent_endpoint(self) -> None:
        # The endpoint is what a run measures; it stays explicit on the command.
        with TemporaryDirectory() as tmp:
            with self.assertRaises(env_profile.ProfileError) as cm:
                env_profile.load_profile(
                    self._write(tmp, '[provider]\nurl = "http://127.0.0.1:9/v1/chat"\n'))
        self.assertIn("unknown key 'url'", str(cm.exception))

    def test_a_model_must_be_a_non_empty_string(self) -> None:
        with TemporaryDirectory() as tmp:
            with self.assertRaises(env_profile.ProfileError):
                env_profile.load_profile(self._write(tmp, "[models]\nsimulated_user = 3\n"))
            with self.assertRaises(env_profile.ProfileError):
                env_profile.load_profile(self._write(tmp, '[models]\nsimulated_user = ""\n'))

    def test_missing_file_fails(self) -> None:
        with self.assertRaises(env_profile.ProfileError):
            env_profile.load_profile("/nonexistent/profile.toml")


class ApplyProfileTest(unittest.TestCase):
    def test_apply_overrides_ambient_env(self) -> None:
        prof = env_profile.Profile(
            env_overrides={"EVENWHEN_JUDGE_MODEL": "profile-model"}
        )
        with mock.patch.dict(os.environ, {"EVENWHEN_JUDGE_MODEL": "stale-shell-value",
                                          "OTHER": "keep"}):
            env_profile.apply_profile(prof)
            # Declaring in the profile beats a stale ambient export.
            self.assertEqual(os.environ["EVENWHEN_JUDGE_MODEL"], "profile-model")
            self.assertEqual(os.environ["OTHER"], "keep")


class ArgvExtractionTest(unittest.TestCase):
    def test_space_and_equals_forms(self) -> None:
        self.assertEqual(
            env_profile.profile_path_from_argv(["run", "--profile", "p.toml", "--x"]),
            "p.toml",
        )
        self.assertEqual(
            env_profile.profile_path_from_argv(["run", "--profile=p.toml"]), "p.toml"
        )

    def test_absent_returns_none(self) -> None:
        self.assertIsNone(env_profile.profile_path_from_argv(["run", "--package", "t"]))


if __name__ == "__main__":
    unittest.main()


class RatesTableTest(unittest.TestCase):
    def _load(self, text: str):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "profile.toml"
            path.write_text(text, encoding="utf-8")
            return env_profile.load_profile(str(path))

    def test_a_rates_table_materializes_as_one_declared_rate_card(self):
        from evenwhen.core import model_rates
        profile = self._load('''
[rates]
"acme/own-model" = [0.5, 0.05, 1.5]
"other/x" = [3, 3, 3]
"cached/y" = [1, 0.1, 4, 1.25]
''')
        card = profile.env_overrides[model_rates.MODEL_RATES_ENV]
        self.assertEqual(model_rates.parse_rate_specs(card.split(";")),
                         {"acme/own-model": (0.5, 0.05, 1.5), "other/x": (3.0, 3.0, 3.0),
                          "cached/y": (1.0, 0.1, 4.0, 1.25)})

    def test_a_bad_rate_entry_fails_at_load(self):
        for body in ('"acme/x" = [0.5, 0.05]', '"acme/x" = [0.5, -1, 1]',
                     '"acme/x" = "0.5,0.05,1.5"', '"acme/x" = [1, 1, 1, 1, 1, 1]'):
            with self.assertRaises(env_profile.ProfileError):
                self._load("[rates]\n" + body + "\n")
        with self.assertRaises(env_profile.ProfileError):
            self._load("[rates]\n")
