"""Phase 16 · P1-8 复核：durable shadow 503 与 n8n continueOnFail 的真实影响。

计划 §4.8 要求：不改 n8n，只在 Python 与离线工作流模拟中验证。
本文件做两件事（全部离线、只读 JSON）：
  1. 静态核对 7 份生产工作流：`durable_shadow` 节点确为 `continueOnFail=True`；
  2. 模拟该节点 503 后，后续 `claim_msg` / `redis_chat` 仍把消息写入 MySQL，
     证明"durable 影子缺失"不等于"消息丢失"，避免夸大或掩盖风险。
"""
import importlib.util as _ilu
import json
import os
import sys
import unittest
from glob import glob

_HERE = os.path.dirname(os.path.abspath(__file__))
_V2 = os.path.dirname(_HERE)
_ROOT = os.path.dirname(_V2)
for _p in (_V2,):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from api import dbchat, durable                      # noqa: E402
from common_func import client_data                  # noqa: E402
from common_func.reliability import normalize_event   # noqa: E402

_spec = _ilu.spec_from_file_location(
    "phase16_6001_fakes", os.path.join(_V2, "tests", "messaging", "fakes.py"))
fakes = _ilu.module_from_spec(_spec)
_spec.loader.exec_module(fakes)

_WORKFLOW_DIR = os.path.join(_ROOT, "N8N_Workflow")
PHONE = "8613@c.us"
RECIPIENT = "ethan.dai"
INSTANCE = "instance163251"


def _load(path):
    data = json.load(open(path, encoding="utf-8"))
    if isinstance(data, list):
        data = data[0]
    return data


def _reachable_urls(data):
    """从 durable_shadow 出发，沿 connections 收集下游节点 URL。"""
    nodes = {n.get("name"): n for n in data.get("nodes", [])}
    conns = data.get("connections", {})
    seen, stack, urls = set(), ["durable_shadow"], []
    while stack:
        name = stack.pop()
        if name in seen:
            continue
        seen.add(name)
        node = nodes.get(name) or {}
        url = (node.get("parameters") or {}).get("url") or ""
        if url:
            urls.append(url)
        for branch in (conns.get(name) or {}).get("main") or []:
            for link in branch or []:
                nxt = link.get("node")
                if nxt:
                    stack.append(nxt)
    return urls


class TestN8nDurableFailureImpact(unittest.TestCase):
    def test_all_workflows_continue_after_durable_failure(self):
        files = sorted(glob(os.path.join(_WORKFLOW_DIR, "*.json")))
        self.assertEqual(len(files), 7, files)
        for path in files:
            data = _load(path)
            node = next((n for n in data.get("nodes", [])
                         if n.get("name") == "durable_shadow"), None)
            self.assertIsNotNone(node, path)
            self.assertTrue(node.get("continueOnFail"), path)
            urls = _reachable_urls(data)
            self.assertTrue(any("/db/claim_msg" in u for u in urls),
                            f"{os.path.basename(path)} 下游缺少 claim_msg")
            # 主链路：redis_chat（archive+conversations）；IFP 链路：new_chat（conversations）
            self.assertTrue(any("/db/redis_chat" in u or "/db/new_chat" in u
                                for u in urls),
                            f"{os.path.basename(path)} 下游缺少消息落库入口")


class TestLegacyPersistenceWhenDurableFails(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = fakes.FakeDB()
        self._patcher = fakes.patch_connections(self.db)
        self._patcher.__enter__()

    def tearDown(self):
        self._patcher.__exit__(None, None, None)

    async def test_message_still_persisted_when_durable_event_503(self):
        payload = fakes.inbound_payload()
        # n8n 侧 continueOnFail=True：durable_event 503 被吞，流程继续。
        self.db.fail_conn = True
        res = await durable.durable_event(fakes.FakeRequest(payload))
        self.assertEqual(getattr(res, "status_code", 200), 503)
        self.db.fail_conn = False

        norm = normalize_event(payload)
        claim = await dbchat.claim_msg(norm["provider_msg_id"], norm["instance"],
                                       event_type=norm["event_type"])
        stored = await client_data.save_to_mysql_async(fakes.legacy_message(norm))
        self.assertTrue(claim["fresh"])
        self.assertIs(stored, True)
        self.assertEqual(len(self.db.archive), 1)
        self.assertEqual(len(self.db.conversations), 1)
        # 代价：durable 影子事件缺失（恢复/对账能力下降），但消息本体不丢。
        self.assertEqual(self.db.inbox_events, {})
        self.assertEqual(self.db.inbox_messages, {})


if __name__ == "__main__":
    unittest.main()
