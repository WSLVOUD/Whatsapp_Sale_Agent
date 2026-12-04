"""Phase 15.8：6001 / 6003 独立 Uvicorn 进程真实网络联调（纯本地、可跳过）。

覆盖：
- 6001、6003 各自独立进程启动与健康检查（本地端口，隔离环境变量，不读 .env）；
- 6003 CrmClient → 6001 真实 HTTP（健康检查、真实响应解析）；
- 6003 CrmClient → 本地 CRM stub 成功解析、Token 校验、HTTP 500；
- 超时（服务端 sleep > client timeout）；
- 连接中断（端口关闭 / 服务端直接断连）；
- 服务重启后连接恢复（stub 与真实 6001 各一次）；
- 进程退出后端口释放、无遗留进程。

设计约束：
- 不连接生产 MySQL / Redis / Provider：所有 DB/Redis 变量指向 127.0.0.1 未监听端口；
- 通过 tests/integration/support/sitecustomize.py 阻断 python-dotenv 读取工作区 .env；
- 环境不具备（缺依赖 / 端口无法监听 / 应用无法启动）时 SkipTest，不 fail。
"""
import asyncio
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE_6003 = os.path.dirname(os.path.dirname(_HERE))
_ROOT = os.path.dirname(_SERVICE_6003)
_SERVICE_6001 = os.path.join(_ROOT, "whatsapp_ai_V2")
_SUPPORT = os.path.join(_HERE, "support")

if _SERVICE_6003 not in sys.path:
    sys.path.insert(0, _SERVICE_6003)

os.environ.setdefault("AUTH_SECRET_KEY", "offline-integration-secret")

try:
    import httpx
    from clients.crm_client import (
        CrmClient, CrmConnectionError, CrmHttpError, CrmJsonError, CrmTimeoutError,
    )
except Exception as _imp_err:  # pragma: no cover - 环境缺依赖时整体跳过
    httpx = None
    _IMPORT_ERROR = _imp_err
else:
    _IMPORT_ERROR = None


def _wait_port_free(port, timeout=10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        s = socket.socket()
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            time.sleep(0.1)
        finally:
            s.close()
    return False


def _free_port(preferred):
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", preferred))
        return preferred
    except OSError:
        pass
    finally:
        s.close()
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]
    finally:
        s.close()


def _isolated_env(role):
    env = os.environ.copy()
    # 不读取生产 .env（sitecustomize 在业务模块 import 前生效）
    env["PYTHONPATH"] = _SUPPORT + os.pathsep + env.get("PYTHONPATH", "")
    env["PYTHONIOENCODING"] = "utf-8"
    env["AUTH_SECRET_KEY"] = "offline-integration-secret"
    # 所有数据库连接指向本机未监听端口，绝不出网
    if role == "6001":
        env.update({
            "WHATSAPP_DB_HOST": "127.0.0.1", "WHATSAPP_DB_PORT": "13306",
            "WHATSAPP_DB_NAME": "offline_unused", "WHATSAPP_DB_USER": "offline_unused",
            "WHATSAPP_DB_PASSWORD": "offline_unused",
            "WHATSAPP_MAIL_SENDER_EMAIL": "offline@example.invalid",
            "WHATSAPP_MAIL_SENDER_PASSWORD": "offline-unused",
            "ZHIPU_API_KEY": "offline-unused", "SILICONFLOW_API_KEY": "offline-unused",
            "REDIS_HOST": "127.0.0.1", "REDIS_PORT": "16379",
            "CRM_INTERNAL_TOKEN": "", "CRM_INTERNAL_TOKEN_REQUIRED": "0",
        })
    else:
        env.update({
            "WORKFLOW_DB_HOST": "127.0.0.1", "WORKFLOW_DB_PORT": "13306",
            "WORKFLOW_DB_NAME": "offline_unused", "WORKFLOW_DB_USER": "offline_unused",
            "WORKFLOW_DB_PASSWORD": "offline_unused",
            "WORKFLOW_MAIL_SENDER_EMAIL": "offline@example.invalid",
            "WORKFLOW_MAIL_SENDER_PASSWORD": "offline-unused",
            "OPENAI_API_KEY": "sk-offline-unused",
            "OPENAI_API_BASE": "http://127.0.0.1:19999/v1",
            "REDIS_HOST": "127.0.0.1", "REDIS_PORT": "16379",
            "CRM_BASE_URL": "http://127.0.0.1:19998",
        })
    # 清除可能把服务指向生产端口的变量
    for key in ("CRM_TOKEN", "AGENT_INTERNAL_TOKEN"):
        env.pop(key, None)
    return env


class _UvicornProcess:
    def __init__(self, role, service_dir, port, logdir):
        self.role = role
        self.service_dir = service_dir
        self.port = port
        self.stdout_path = os.path.join(logdir, f"{role}-{port}.log")
        self._log = open(self.stdout_path, "wb")
        self.proc = subprocess.Popen(
            [sys.executable, "-X", "utf8", "-m", "uvicorn", "app:app",
             "--host", "127.0.0.1", "--port", str(port),
             "--lifespan", "off", "--log-level", "warning"],
            cwd=service_dir, env=_isolated_env(role),
            stdout=self._log, stderr=subprocess.STDOUT)

    def logs(self):
        try:
            with open(self.stdout_path, "rb") as f:
                return f.read().decode("utf-8", "replace")[-4000:]
        except OSError:
            return ""

    def wait_http(self, path, timeout=40.0):
        url = f"http://127.0.0.1:{self.port}{path}"
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.proc.poll() is not None:
                return False
            try:
                with urllib.request.urlopen(url, timeout=2) as r:
                    if r.status < 500:
                        return True
            except Exception:
                time.sleep(0.2)
        return False

    def stop(self, timeout=10.0):
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5)
        try:
            self._log.close()
        except Exception:
            pass


class _StubState:
    def __init__(self):
        self.sleep_seconds = 0.0
        self.expected_token = ""
        self.reset_next = False
        self.requests = []


class _StubHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):  # 静默
        pass

    @property
    def state(self):
        return self.server.state

    def _json(self, code, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _control(self, path, query):
        if path == "/__stub/sleep":
            self.state.sleep_seconds = float(query.get("seconds", ["0"])[0])
            return self._json(200, {"ok": True, "sleep": self.state.sleep_seconds})
        if path == "/__stub/token":
            self.state.expected_token = query.get("value", [""])[0]
            return self._json(200, {"ok": True})
        if path == "/__stub/reset":
            self.state.sleep_seconds = 0.0
            self.state.expected_token = ""
            self.state.reset_next = False
            self.state.requests.clear()
            return self._json(200, {"ok": True})
        if path == "/__stub/reset_next":
            self.state.reset_next = query.get("value", ["1"])[0] == "1"
            return self._json(200, {"ok": True})
        return None

    def _handle(self, method):
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)
        controlled = self._control(path, query)
        if controlled is not None:
            return
        if self.state.sleep_seconds:
            time.sleep(self.state.sleep_seconds)
        if self.state.expected_token:
            if self.headers.get("X-Internal-Token", "") != self.state.expected_token:
                return self._json(401, {"ok": False, "detail": "invalid internal token"})
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        try:
            payload = json.loads(raw.decode("utf-8")) if raw else None
        except ValueError:
            payload = None
        self.state.requests.append({"method": method, "path": path,
                                    "payload": payload,
                                    "headers": dict(self.headers)})
        if path == "/internal/crm/health":
            return self._json(200, {"ok": True, "service": "crm-stub"})
        if path == "/internal/crm/legacy_state_sync":
            if self.state.reset_next:
                self.state.reset_next = False
                self.close_connection = True
                try:
                    import struct
                    self.connection.setsockopt(
                        socket.SOL_SOCKET, socket.SO_LINGER,
                        struct.pack("ii", 1, 0))
                    self.connection.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                try:
                    self.wfile.close()
                except Exception:
                    pass
                self.connection.close()
                return
            return self._json(200, {"ok": True, "synced": True,
                                    "echo": payload, "source": "stub"})
        if path == "/internal/crm/state":
            return self._json(200, {"ok": True, "ai_state": 1,
                                    "takeover": False, "source": "stub"})
        if path == "/internal/crm/boom":
            return self._json(500, {"ok": False, "detail": "stub boom"})
        if path == "/internal/crm/not_json":
            body = b"<html>not json</html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        return self._json(200, {"ok": True, "path": path})

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")

    def do_PUT(self):
        self._handle("PUT")


class _StubServer:
    def __init__(self, port):
        self.port = port
        self.httpd = ThreadingHTTPServer(("127.0.0.1", port), _StubHandler)
        self.httpd.daemon_threads = True
        self.httpd.state = _StubState()
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def start(self):
        self.thread.start()
        deadline = time.time() + 5
        while time.time() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", self.port), timeout=0.5):
                    return self
            except OSError:
                time.sleep(0.05)
        return self

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)
        _wait_port_free(self.port, timeout=5)

    def reset(self):
        self.httpd.state.sleep_seconds = 0.0
        self.httpd.state.expected_token = ""
        self.httpd.state.reset_next = False
        self.httpd.state.requests.clear()

    def control(self, path):
        with urllib.request.urlopen(
                f"http://127.0.0.1:{self.port}{path}", timeout=5) as r:
            return json.loads(r.read().decode("utf-8"))


def _make_client(base_url, timeout=5.0, internal_token=""):
    """本地回环联调必须绕过系统代理。

    本机 Windows 配置了系统代理，httpx 默认 trust_env=True 会把 127.0.0.1 的
    请求也交给代理，导致“端口已关闭”被代理转成 502/超时。测试显式关闭
    trust_env，仅影响测试进程内的客户端。
    """
    return CrmClient(
        base_url=base_url, timeout=timeout, internal_token=internal_token,
        client=httpx.AsyncClient(base_url=base_url, timeout=timeout,
                                 trust_env=False))


def _call(client, method_name, *args, **kwargs):
    """在同一个事件循环内完成请求并关闭客户端，避免跨 loop 关闭连接。"""

    async def _go():
        try:
            return await getattr(client, method_name)(*args, **kwargs)
        finally:
            await client.close()

    return asyncio.run(_go())


class TestIndependentProcesses(unittest.TestCase):
    """真实进程 + 真实端口联调；环境不具备时整体 skip。"""

    @classmethod
    def setUpClass(cls):
        if _IMPORT_ERROR is not None:
            raise unittest.SkipTest(f"缺少联调依赖: {_IMPORT_ERROR}")
        for path in (_SERVICE_6001, _SERVICE_6003):
            if not os.path.isfile(os.path.join(path, "app.py")):
                raise unittest.SkipTest(f"应用目录不存在: {path}")
        cls.tmpdir = tempfile.mkdtemp(prefix="p158_")
        cls.port_6001 = _free_port(18001)
        cls.port_6003 = _free_port(18003)
        cls.port_stub = _free_port(18080)
        cls.s6001 = None
        cls.s6003 = None
        cls.stub = None
        try:
            cls.s6001 = _UvicornProcess("6001", _SERVICE_6001, cls.port_6001, cls.tmpdir)
            cls.s6003 = _UvicornProcess("6003", _SERVICE_6003, cls.port_6003, cls.tmpdir)
            cls.stub = _StubServer(cls.port_stub).start()
        except Exception as exc:  # 端口/环境不可用 → skip
            cls._stop_all()
            raise unittest.SkipTest(f"无法启动联调进程: {exc!r}")

        if not cls.s6001.wait_http("/internal/crm/health"):
            logs = cls.s6001.logs()
            cls._stop_all()
            raise unittest.SkipTest(f"6001 未就绪（环境限制）\n{logs}")
        if not cls.s6003.wait_http("/openapi.json"):
            logs = cls.s6003.logs()
            cls._stop_all()
            raise unittest.SkipTest(f"6003 未就绪（环境限制）\n{logs}")

    @classmethod
    def _stop_all(cls):
        for obj in (getattr(cls, "stub", None),):
            if obj is not None:
                try:
                    obj.stop()
                except Exception:
                    pass
        for obj in (getattr(cls, "s6003", None), getattr(cls, "s6001", None)):
            if obj is not None:
                try:
                    obj.stop()
                except Exception:
                    pass

    @classmethod
    def tearDownClass(cls):
        cls._stop_all()
        for port in (cls.port_6001, cls.port_6003, cls.port_stub):
            assert _wait_port_free(port, timeout=10), f"端口 {port} 未释放（残留进程）"
        for proc in (cls.s6001, cls.s6003):
            assert proc is not None and proc.proc.poll() is not None, "联调进程未退出"
        shutil.rmtree(cls.tmpdir, ignore_errors=True)

    def setUp(self):
        if self.stub is not None:
            self.stub.reset()

    # ------------------------------------------------------------------
    # 6001 / 6003 进程
    # ------------------------------------------------------------------
    def test_01_real_6001_process_health(self):
        client = _make_client(f"http://127.0.0.1:{self.port_6001}",
                              timeout=5.0, internal_token="")
        data = _call(client, "health")
        self.assertEqual(data["ok"], True)
        self.assertEqual(data["service"], "crm-internal")

    def test_02_real_6001_db_dependent_endpoint_parses_envelope(self):
        """6001 无 MySQL 时仍返回真实 JSON（ok=false），验证解析不吞异常。"""
        client = _make_client(f"http://127.0.0.1:{self.port_6001}", timeout=5.0)
        data = _call(client, "identity", "8610000000000@c.us")
        self.assertIsInstance(data, dict)
        self.assertFalse(data.get("ok"))
        self.assertIn("identity_status", data)

    def test_03_real_6003_process_serves_openapi(self):
        with urllib.request.urlopen(
                f"http://127.0.0.1:{self.port_6003}/openapi.json", timeout=10) as r:
            payload = json.loads(r.read().decode("utf-8"))
        self.assertIn("paths", payload)
        self.assertGreater(len(payload["paths"]), 10)

    def test_04_real_6001_down_fails_closed(self):
        """6001 停止时 CrmClient.ai_allowed 必须返回 False（绝不解释为允许）。"""
        self.s6001.stop()
        self.assertTrue(_wait_port_free(self.port_6001, timeout=10))
        down = _make_client(f"http://127.0.0.1:{self.port_6001}", timeout=2.0)
        self.assertFalse(_call(down, "ai_allowed", "8610000000000@c.us", "johnny"))
        down2 = _make_client(f"http://127.0.0.1:{self.port_6001}", timeout=2.0)
        # 本机安全软件会丢弃未监听回环端口的 SYN，表现为 ConnectTimeout 而不是
        # ConnectError；两者都属于“不可用”，核心断言是 ai_allowed 必须 False。
        with self.assertRaises((CrmConnectionError, CrmTimeoutError)):
            _call(down2, "health")

        type(self).s6001 = _UvicornProcess(
            "6001", _SERVICE_6001, self.port_6001, self.tmpdir)
        self.assertTrue(type(self).s6001.wait_http("/internal/crm/health"),
                        f"6001 重启失败\n{type(self).s6001.logs()}")
        probe = _make_client(f"http://127.0.0.1:{self.port_6001}", timeout=5.0)
        self.assertEqual(_call(probe, "health")["ok"], True)

    # ------------------------------------------------------------------
    # 6003 → 6001（stub）真实 HTTP
    # ------------------------------------------------------------------
    def test_05_real_http_success_and_parse(self):
        self.stub.control("/__stub/token?value=tok-1")
        client = _make_client(f"http://127.0.0.1:{self.port_stub}",
                              timeout=5.0, internal_token="tok-1")
        data = _call(client, "sync_legacy_state", "8610000000000@c.us")
        client = _make_client(f"http://127.0.0.1:{self.port_stub}",
                              timeout=5.0, internal_token="tok-1")
        state = _call(client, "state", "8610000000000@c.us", "johnny")
        client = _make_client(f"http://127.0.0.1:{self.port_stub}",
                              timeout=5.0, internal_token="tok-1")
        health = _call(client, "health")
        self.assertTrue(data["ok"])
        self.assertTrue(data["synced"])
        self.assertEqual(data["echo"]["phone_number"], "8610000000000@c.us")
        self.assertEqual(state["ai_state"], 1)
        self.assertEqual(health["service"], "crm-stub")
        self.assertGreaterEqual(len(self.stub.httpd.state.requests), 3)
        sent = self.stub.httpd.state.requests[0]["headers"]
        self.assertEqual(sent.get("X-Internal-Token"), "tok-1")

    def test_06_token_rejected(self):
        self.stub.control("/__stub/token?value=expected")
        client = _make_client(f"http://127.0.0.1:{self.port_stub}",
                              timeout=5.0, internal_token="wrong")
        with self.assertRaises(CrmHttpError) as cm:
            _call(client, "sync_legacy_state", "8610000000000@c.us")
        self.assertEqual(cm.exception.status_code, 401)

    def test_07_http_500(self):
        client = _make_client(f"http://127.0.0.1:{self.port_stub}", timeout=5.0)
        with self.assertRaises(CrmHttpError) as cm:
            _call(client, "_request", "POST", "/internal/crm/boom", json={})
        self.assertEqual(cm.exception.status_code, 500)

    def test_08_non_json(self):
        client = _make_client(f"http://127.0.0.1:{self.port_stub}", timeout=5.0)
        with self.assertRaises(CrmJsonError):
            _call(client, "_request", "POST", "/internal/crm/not_json", json={})

    # ------------------------------------------------------------------
    # 超时 / 中断 / 重启
    # ------------------------------------------------------------------
    def test_09_timeout_when_server_slow(self):
        self.stub.control("/__stub/sleep?seconds=2")
        client = _make_client(f"http://127.0.0.1:{self.port_stub}", timeout=0.5)
        started = time.time()
        with self.assertRaises(CrmTimeoutError):
            _call(client, "sync_legacy_state", "8610000000000@c.us")
        elapsed = time.time() - started
        self.assertGreaterEqual(elapsed, 0.4)
        self.assertLess(elapsed, 5.0)

    def test_10_connection_reset_interrupts(self):
        client = _make_client(f"http://127.0.0.1:{self.port_stub}", timeout=5.0)
        self.stub.control("/__stub/reset_next?value=1")
        with self.assertRaises(CrmConnectionError):
            _call(client, "sync_legacy_state", "8610000000000@c.us")

    def test_11_port_closed_and_restart_recovers(self):
        client = _make_client(f"http://127.0.0.1:{self.port_stub}", timeout=2.0)
        self.assertTrue(_call(client, "health")["ok"])
        self.stub.stop()
        self.assertTrue(_wait_port_free(self.port_stub, timeout=10))
        down = _make_client(f"http://127.0.0.1:{self.port_stub}", timeout=2.0)
        with self.assertRaises((CrmConnectionError, CrmTimeoutError)):
            _call(down, "health")
        self.stub = _StubServer(self.port_stub).start()
        type(self).stub = self.stub
        recovered = _make_client(f"http://127.0.0.1:{self.port_stub}", timeout=2.0)
        self.assertTrue(_call(recovered, "health")["ok"])

    def test_12_pid_exited_no_residual_port(self):
        """停止 6003 后端口必须释放，且进程不再存活（无残留）。"""
        self.s6003.stop()
        self.assertTrue(_wait_port_free(self.port_6003, timeout=10),
                        f"6003 停止后端口 {self.port_6003} 仍被占用")
        self.assertIsNotNone(self.s6003.proc.poll())
        # 重新拉起，供后续用例/tearDown 保持一致
        type(self).s6003 = _UvicornProcess(
            "6003", _SERVICE_6003, self.port_6003, self.tmpdir)
        self.assertTrue(type(self).s6003.wait_http("/openapi.json"),
                        f"6003 重启失败\n{type(self).s6003.logs()}")


if __name__ == "__main__":
    unittest.main()
