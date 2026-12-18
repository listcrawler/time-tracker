from subprocess import CompletedProcess
from unittest import TestCase
from unittest.mock import patch

from time_tracker.integrations.base import resolve_token


class ResolveTokenTests(TestCase):
    def test_returns_configured_token_without_shelling_out(self) -> None:
        with patch("time_tracker.integrations.base.subprocess.run") as run:
            token = resolve_token("from-config", host="https://github.com/")
        run.assert_not_called()
        self.assertEqual(token, "from-config")

    def test_normalizes_github_dot_com_host_without_hostname_flag(self) -> None:
        with patch(
            "time_tracker.integrations.base.subprocess.run",
            return_value=CompletedProcess(args=[], returncode=0, stdout="gh-token\n"),
        ) as run:
            token = resolve_token(None, host="https://github.com/")
        run.assert_called_once_with(
            ["gh", "auth", "token"], capture_output=True, text=True, timeout=5
        )
        self.assertEqual(token, "gh-token")

    def test_normalizes_enterprise_host_for_hostname_flag(self) -> None:
        with patch(
            "time_tracker.integrations.base.subprocess.run",
            return_value=CompletedProcess(args=[], returncode=0, stdout="enterprise-token\n"),
        ) as run:
            token = resolve_token(None, host="https://ghe.example.com/")
        run.assert_called_once_with(
            ["gh", "auth", "token", "--hostname", "ghe.example.com"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        self.assertEqual(token, "enterprise-token")
