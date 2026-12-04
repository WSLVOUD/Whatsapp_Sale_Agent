"""n8n 迁移工具测试（离线，不修改任何 workflow）。"""
import json
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(_HERE)
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from tools.migrate_n8n_text_nodes import (
    migrate_node, migrate_workflow, migrate_claim_node, migrate_claim_nodes,
    TARGET_URL,
)  # noqa: E402
from tools.analyze_n8n_send_nodes import classify_url  # noqa: E402


def _node():
    return {
        "name": "回复视频说明",
        "type": "n8n-nodes-base.httpRequest",
        "parameters": {
            "method": "POST",
            "url": "=https://api.ultramsg.com/{{ $('接收消息').item.json.body.instance || 'instance195048' }}/messages/chat",
            "sendBody": True,
            "bodyParameters": {"parameters": [
                {"name": "token", "value": "={{ $('接收消息').item.json.body.token }}"},
                {"name": "to", "value": "={{ $('接收消息').item.json.body.ChatID }}"},
                {"name": "body", "value": "=Here is a short video."},
            ]},
        },
    }


class TestUrlClassification(unittest.TestCase):
    def test_kinds(self):
        base = "https://api.ultramsg.com/instance1/messages/{}"
        self.assertEqual(classify_url(base.format("chat")), "text")
        self.assertEqual(classify_url(base.format("video")), "video")
        self.assertEqual(classify_url(base.format("image")), "image")
        self.assertEqual(classify_url(base.format("document")), "document")
        self.assertEqual(classify_url("https://example.com/x"), "")


class TestNodeMigration(unittest.TestCase):
    def test_url_and_body_rewritten(self):
        old = _node()
        new = migrate_node(old)
        self.assertEqual(new["parameters"]["url"], TARGET_URL)
        params = {p["name"]: p["value"]
                  for p in new["parameters"]["bodyParameters"]["parameters"]}
        self.assertEqual(params["source"], "n8n")
        self.assertIn("instance195048", params["instance"])
        self.assertEqual(params["to"], "={{ $('接收消息').item.json.body.ChatID }}")
        self.assertEqual(params["text"], "=Here is a short video.")
        self.assertNotIn("token", params, "token 不应再出现在 n8n 节点里")

    def test_original_node_not_mutated(self):
        old = _node()
        before = json.dumps(old, sort_keys=True, ensure_ascii=False)
        migrate_node(old)
        self.assertEqual(before, json.dumps(old, sort_keys=True, ensure_ascii=False))

    def test_workflow_migration_counts_and_keeps_other_nodes(self):
        data = {"name": "w", "nodes": [
            _node(),
            {"name": "接收消息", "type": "n8n-nodes-base.webhook", "parameters": {}},
            {"name": "回复用户", "type": "n8n-nodes-base.httpRequest",
             "parameters": {"url": "=https://api.ultramsg.com/x/messages/video"}},
        ]}
        out, migrated = migrate_workflow(data)
        self.assertEqual(migrated, ["回复视频说明"])
        self.assertEqual(len(out["nodes"]), 3)
        # 媒体节点保持原样，留给 Phase 5 后续迁移
        self.assertIn("/messages/video", out["nodes"][2]["parameters"]["url"])


class TestClaimNodeMigration(unittest.TestCase):
    def _claim(self):
        return {
            "name": "查重消息",
            "type": "n8n-nodes-base.httpRequest",
            "parameters": {
                "method": "POST",
                "url": "http://172.17.0.1:6001/db/claim_msg",
                "sendQuery": True,
                "queryParameters": {"parameters": [
                    {"name": "msgid", "value": "={{ $json.body.data.id }}"},
                    {"name": "instance", "value": "={{ $json.body.instance }}"},
                ]},
            },
        }

    def test_adds_own_event_params(self):
        new = migrate_claim_node(self._claim())
        names = {p["name"] for p in new["parameters"]["queryParameters"]["parameters"]}
        self.assertIn("from_me", names)
        self.assertIn("event_type", names)

    def test_is_idempotent(self):
        once = migrate_claim_node(self._claim())
        twice = migrate_claim_node(once)
        self.assertEqual(
            len(twice["parameters"]["queryParameters"]["parameters"]),
            len(once["parameters"]["queryParameters"]["parameters"]))

    def test_original_not_mutated(self):
        old = self._claim()
        before = json.dumps(old, sort_keys=True, ensure_ascii=False)
        migrate_claim_node(old)
        self.assertEqual(before, json.dumps(old, sort_keys=True, ensure_ascii=False))


class TestRealExports(unittest.TestCase):
    def test_repo_exports_are_untouched_and_migratable(self):
        wf = os.path.join(os.path.dirname(_SERVICE), "tests", "fixtures", "n8n_unpatched")
        if not os.path.isdir(wf):
            self.skipTest("no n8n_workflow dir")
        total = 0
        claims = 0
        for fn in os.listdir(wf):
            if not fn.endswith(".json"):
                continue
            with open(os.path.join(wf, fn), encoding="utf-8") as f:
                data = json.load(f)
            _out, migrated = migrate_workflow(data)
            _out2, claim_migrated = migrate_claim_nodes(data)
            total += len(migrated)
            claims += len(claim_migrated)
            # 原文件里的直发节点必须还在（迁移只生成副本）
            still = [n for n in data["nodes"]
                     if "ultramsg.com" in str((n.get("parameters") or {}).get("url") or "")
                     and "/messages/chat" in str((n.get("parameters") or {}).get("url") or "")]
            self.assertEqual(len(still), len(migrated))
        self.assertEqual(total, 3, "当前仓库导出里应有 3 个文本直发节点")
        self.assertEqual(claims, 7, "7 个 workflow 各应有 1 个 claim_msg 节点")


if __name__ == "__main__":
    unittest.main(verbosity=2)
