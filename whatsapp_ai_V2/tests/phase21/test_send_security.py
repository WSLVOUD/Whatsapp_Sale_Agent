"""Phase 21 第一批：6001 发送安全与导入副作用测试（离线，Mock Provider）。

覆盖计划 §8.3/§8.4 要求：

* import ``agent_tools.send_video`` / ``send_pdf`` 不发起任何 HTTP；
* 模块中不再出现明文 UltraMsg Token / 硬编码真实客户号码；
* 测试模式 Gate 默认拒绝，拒绝时不发 HTTP；
* 缺少凭证时 fail closed（不发请求，返回明确原因）；
* 凭证只从环境变量读取（``ULTRAMSG_ACCOUNTS`` / ``ULTRAMSG_TOKEN_*``）。
"""
import asyncio
import importlib
import os
import sys
import unittest
from unittest import mock

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

SEND_PHONE = "8613925000000"          # 任意非白名单号码（不是客户号码）
TEST_PHONE = "8619926823167"          # 计划 §3.1 唯一授权号码（仅用于格式断言）


def setUpModule():
    # Phase 26: these cases target the Phase18 gate; open the outer guard explicitly.
    global _PHASE26_GUARD
    _PHASE26_GUARD = mock.patch(
        "common_func.send_guard.check_real_send",
        return_value=(True, "allowed"))
    _PHASE26_GUARD.start()


def tearDownModule():
    _PHASE26_GUARD.stop()


def _clear_provider_env(env_patch):
    for key in list(env_patch):
        if key.startswith(("ULTRAMSG_", "PHASE18_")):
            env_patch.pop(key)
    return env_patch


class TestImportSideEffects(unittest.TestCase):
    def test_import_does_not_send(self):
        calls = []
        with mock.patch("requests.post",
                        side_effect=lambda *a, **k: calls.append((a, k))), \
                mock.patch("requests.request",
                           side_effect=lambda *a, **k: calls.append((a, k))):
            importlib.import_module("agent_tools.send_video")
            importlib.import_module("agent_tools.send_pdf")
        self.assertEqual(calls, [], "import 时不应发起任何 HTTP 请求")

    def test_modules_have_no_hardcoded_target_or_token(self):
        for name in ("send_video.py", "send_pdf.py"):
            path = os.path.join(_SERVICE, "agent_tools", name)
            with open(path, encoding="utf-8") as f:
                src = f.read()
            self.assertNotIn("api.ultramsg.com", src, f"{name} 不应直接拼接 Provider URL")
            self.assertNotRegex(src, r"\b86\d{9,}@c\.us\b", f"{name} 不应硬编码客户号码")
            self.assertNotRegex(src, r"token\s*=\s*[\"'][A-Za-z0-9]{12,}[\"']",
                                f"{name} 不应硬编码 Token")


class TestGateFailClosed(unittest.TestCase):
    def setUp(self):
        self.env = _clear_provider_env(dict(os.environ))
        self.env["PHASE18_TEST_MODE"] = "1"
        self.env.pop("PHASE18_ALLOW_REAL_SEND", None)
        self.env["ULTRAMSG_ACCOUNTS"] = '{"ethan.dai": ["instance163251", "dummy-token"]}'
        self._patch = mock.patch.dict(os.environ, self.env, clear=True)
        self._patch.start()

    def tearDown(self):
        self._patch.stop()

    def test_denied_without_env_authorization(self):
        from agent_tools import send_video, send_pdf
        with mock.patch("requests.post") as post:
            video = send_video.send_video("http://example.invalid/v.mp4", SEND_PHONE)
            pdf = send_pdf.send_pdf("http://example.invalid/f.pdf", SEND_PHONE)
        self.assertEqual(post.call_count, 0, "Gate 拒绝时不得发 HTTP")
        self.assertFalse(video["sent"])
        self.assertFalse(pdf["sent"])
        self.assertIn("phase18_gate", video["reason"])
        self.assertIn("phase18_gate", pdf["reason"])

    def test_denied_for_non_whitelisted_target(self):
        os.environ["PHASE18_ALLOW_REAL_SEND"] = "YES"
        from agent_tools import send_video
        with mock.patch("requests.post") as post:
            result = send_video.send_video("http://example.invalid/v.mp4", SEND_PHONE)
        self.assertEqual(post.call_count, 0)
        self.assertIn("recipient_not_whitelisted", result["reason"])

    def test_denied_for_group_or_lid_target(self):
        os.environ["PHASE18_ALLOW_REAL_SEND"] = "YES"
        from agent_tools import send_video
        with mock.patch("requests.post") as post:
            group = send_video.send_video("http://example.invalid/v.mp4", "123456@g.us")
            lid = send_video.send_video("http://example.invalid/v.mp4", TEST_PHONE + "@lid")
        self.assertEqual(post.call_count, 0)
        self.assertFalse(group["sent"])
        self.assertFalse(lid["sent"])


class TestCredentialSource(unittest.TestCase):
    def test_fail_closed_without_credentials(self):
        env = _clear_provider_env(dict(os.environ))
        env.pop("PHASE18_TEST_MODE", None)
        with mock.patch.dict(os.environ, env, clear=True):
            from agent_tools import send_video
            with mock.patch("requests.post") as post:
                result = send_video.send_video("http://example.invalid/v.mp4", SEND_PHONE)
        self.assertEqual(post.call_count, 0, "没有凭证时不应发请求")
        self.assertFalse(result["sent"])
        self.assertEqual(result["reason"], "no_credentials")

    def test_accounts_from_json_env(self):
        from common_func import ultramsg_provider
        env = _clear_provider_env(dict(os.environ))
        env["ULTRAMSG_ACCOUNTS"] = '{"ethan.dai": ["instance163251", "dummy-token"]}'
        with mock.patch.dict(os.environ, env, clear=True):
            accounts = ultramsg_provider.accounts()
        self.assertEqual(accounts.get("ethan.dai"), ("instance163251", "dummy-token"))

    def test_accounts_from_per_account_env(self):
        from common_func import ultramsg_provider
        env = _clear_provider_env(dict(os.environ))
        env.pop("ULTRAMSG_ACCOUNTS", None)
        env["ULTRAMSG_TOKEN_ETHAN_DAI"] = "dummy-token"
        with mock.patch.dict(os.environ, env, clear=True):
            accounts = ultramsg_provider.accounts()
        self.assertEqual(accounts.get("ethan.dai"), ("instance163251", "dummy-token"))

    def test_missing_token_skips_account(self):
        from common_func import ultramsg_provider
        env = _clear_provider_env(dict(os.environ))
        env.pop("ULTRAMSG_ACCOUNTS", None)
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertNotIn("ethan.dai", ultramsg_provider.accounts())


class TestContactSendAdapter(unittest.TestCase):
    """Phase 21 §8.3：6001 名片发送也走 Provider 适配器 + Gate。"""

    def test_gate_denies_before_http(self):
        env = _clear_provider_env(dict(os.environ))
        env["PHASE18_TEST_MODE"] = "1"
        env.pop("PHASE18_ALLOW_REAL_SEND", None)
        with mock.patch.dict(os.environ, env, clear=True):
            from common_func import ultramsg_provider
            with mock.patch("requests.post") as post:
                result = ultramsg_provider.send_contact(
                    SEND_PHONE, "8615818612762@c.us", "instance163251", "dummy")
        self.assertEqual(post.call_count, 0)
        self.assertFalse(result["sent"])
        self.assertEqual(result["status"], "denied")
        self.assertIn("phase18_gate", result["reason"])

    def test_fail_closed_without_credentials(self):
        env = _clear_provider_env(dict(os.environ))
        env.pop("PHASE18_TEST_MODE", None)
        with mock.patch.dict(os.environ, env, clear=True):
            from common_func import ultramsg_provider
            with mock.patch("requests.post") as post:
                result = ultramsg_provider.send_contact(SEND_PHONE, "8615@c.us")
        self.assertEqual(post.call_count, 0)
        self.assertEqual(result["reason"], "no_credentials")

    def test_production_mode_sends_through_adapter(self):
        env = _clear_provider_env(dict(os.environ))
        env.pop("PHASE18_TEST_MODE", None)
        env.pop("PHASE18_ALLOW_REAL_SEND", None)
        response = mock.Mock(status_code=200, text='{"sent":true}',
                             json=lambda: {"sent": True})
        with mock.patch.dict(os.environ, env, clear=True):
            from common_func import ultramsg_provider
            with mock.patch("requests.post", return_value=response) as post:
                result = ultramsg_provider.send_contact(
                    SEND_PHONE, "8615818612762@c.us", "instance163251", "dummy")
        self.assertTrue(result["sent"])
        self.assertEqual(result["data"], {"sent": True})
        self.assertEqual(post.call_count, 1)
        args, _ = post.call_args
        self.assertIn("/instance163251/messages/contact", args[0])


class TestProviderUrlCentralization(unittest.TestCase):
    """Phase 21 §8.2：业务模块不得自行拼接 Provider URL。"""

    def test_api_modules_have_no_provider_url(self):
        api_dir = os.path.join(_SERVICE, "api")
        offenders = []
        for name in os.listdir(api_dir):
            if not name.endswith(".py"):
                continue
            path = os.path.join(api_dir, name)
            with open(path, encoding="utf-8", errors="ignore") as f:
                src = f.read()
            if "api.ultramsg.com" in src or "/messages/contact" in src:
                offenders.append(name)
        self.assertEqual(offenders, [], f"API 层仍拼接 Provider URL: {offenders}")

    def test_agent_tools_delegate_to_provider(self):
        for name in ("send_video.py", "send_pdf.py"):
            path = os.path.join(_SERVICE, "agent_tools", name)
            with open(path, encoding="utf-8") as f:
                src = f.read()
            self.assertIn("ultramsg_provider", src)
            self.assertNotIn("requests.post", src)


class TestSendContactApiMapping(unittest.TestCase):
    """`/client/contact` 适配层：Provider 结果到原有响应的映射保持不变。"""

    def setUp(self):
        from api.client import send_contact
        self.fn = send_contact

    def test_denied_returns_failure_dict(self):
        with mock.patch("common_func.ultramsg_provider.send_contact",
                        return_value={"sent": False, "status": "denied",
                                      "reason": "phase18_gate:test_mode_not_enabled"}):
            result = asyncio.run(self.fn(SEND_PHONE, "8615@c.us", "instance1", "tok"))
        self.assertFalse(result["sent"])
        self.assertIn("phase18_gate", result["reason"])

    def test_success_maps_original_response(self):
        provider_result = {"sent": True, "status": "accepted",
                           "http_status": 200, "response": '{"sent":true}',
                           "data": {"sent": True}}
        with mock.patch("common_func.ultramsg_provider.send_contact",
                        return_value=provider_result), \
                mock.patch("api.client.update_client_business_card",
                           new=mock.AsyncMock()):
            result = asyncio.run(self.fn(SEND_PHONE, "8615@c.us", "instance1", "tok"))
        self.assertTrue(result["success"])
        self.assertEqual(result["data"], {"sent": True})
        self.assertEqual(result["request_params"]["instance"], "instance1")

    def test_non_200_keeps_http_exception(self):
        """既有契约：Provider 非 200 最终由兜底 except 映射为 500。"""
        from fastapi import HTTPException
        provider_result = {"sent": False, "status": "failed", "http_status": 400,
                           "response": "bad request", "data": None}
        with mock.patch("common_func.ultramsg_provider.send_contact",
                        return_value=provider_result):
            with self.assertRaises(HTTPException) as ctx:
                asyncio.run(self.fn(SEND_PHONE, "8615@c.us", "instance1", "tok"))
        self.assertEqual(ctx.exception.status_code, 500)
        self.assertIn("400", str(ctx.exception.detail))


if __name__ == "__main__":
    unittest.main()
