"""美团 CLI 封装单元测试

全程 mock subprocess.run，不依赖真实 meituan 二进制。
验证：命令拼装、凭据经环境变量注入、JSON 解析、错误/超时映射为 MeituanAPIError。
"""
import json
import subprocess
from unittest.mock import patch, MagicMock

import pytest

from integrations.meituan_cli import MeituanCLI
from core.exceptions import MeituanAPIError


@pytest.fixture
def cli():
    return MeituanCLI("ent_001", "ak_test", "sk_test")


def _ok(payload):
    r = MagicMock()
    r.returncode = 0
    r.stdout = json.dumps(payload, ensure_ascii=False)
    r.stderr = ""
    return r


class TestMeituanCLI:

    @patch("integrations.meituan_cli.subprocess.run")
    def test_search_flight_success(self, mock_run, cli):
        mock_run.return_value = _ok({"success": True, "result": {"items": [{"flightNo": "CA1234"}]}})

        resp = cli.search_flight("深圳", "北京", "2026-07-01")

        assert resp["success"] is True
        # 三段凭据应通过环境变量传给 CLI
        _, kwargs = mock_run.call_args
        env = kwargs["env"]
        assert env["MEITUAN_ENTERPRISE_ID"] == "ent_001"
        assert env["MEITUAN_ACCESS_KEY"] == "ak_test"
        assert env["MEITUAN_SECRET_KEY"] == "sk_test"

    @patch("integrations.meituan_cli.subprocess.run")
    def test_search_flight_with_return(self, mock_run, cli):
        mock_run.return_value = _ok({"success": True, "result": {}})

        cli.search_flight("深圳", "北京", "2026-07-01", return_date="2026-07-05")

        args, _ = mock_run.call_args
        cmd = args[0]
        payload = json.loads(cmd[cmd.index("-a") + 1])
        assert payload["returnDate"] == "2026-07-05"

    @patch("integrations.meituan_cli.subprocess.run")
    def test_search_hotel_success(self, mock_run, cli):
        mock_run.return_value = _ok({"success": True, "result": {"hotelList": []}})

        resp = cli.search_hotel("北京", "2026-07-01", "2026-07-02")

        assert resp["success"] is True
        args, _ = mock_run.call_args
        assert "hotel" in args[0]

    @patch("integrations.meituan_cli.subprocess.run")
    def test_search_train_success(self, mock_run, cli):
        mock_run.return_value = _ok({"success": True, "result": {"trainList": []}})

        resp = cli.search_train("深圳", "北京", "2026-07-01")

        assert resp["success"] is True

    @patch("integrations.meituan_cli.subprocess.run")
    def test_api_error_handling(self, mock_run, cli):
        r = MagicMock()
        r.returncode = 1
        r.stdout = ""
        r.stderr = "boom"
        mock_run.return_value = r

        with pytest.raises(MeituanAPIError):
            cli.search_flight("深圳", "北京", "2026-07-01")

    @patch("integrations.meituan_cli.subprocess.run")
    def test_json_parse_error(self, mock_run, cli):
        r = MagicMock()
        r.returncode = 0
        r.stdout = "not-json"
        r.stderr = ""
        mock_run.return_value = r

        with pytest.raises(MeituanAPIError):
            cli.search_flight("深圳", "北京", "2026-07-01")

    @patch("integrations.meituan_cli.subprocess.run")
    def test_timeout_handling(self, mock_run, cli):
        mock_run.side_effect = subprocess.TimeoutExpired(cmd="meituan", timeout=30)

        with pytest.raises(MeituanAPIError):
            cli.search_flight("深圳", "北京", "2026-07-01")
