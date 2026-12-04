"""Phase 27 · N8N 媒体节点迁移（只生成副本）。"""
import unittest

from tools.migrate_n8n_text_nodes import (
    MEDIA_TARGET_URL, migrate_media_node,
)


def _node(kind):
    return {
        "name": "媒体节点",
        "type": "n8n-nodes-base.httpRequest",
        "parameters": {
            "method": "POST",
            "url": f"=https://api.ultramsg.com/instance195048/messages/{kind}",
            "sendBody": True,
            "bodyParameters": {"parameters": [
                {"name": "token", "value": "secret"},
                {"name": "to", "value": "={{ $json.ChatID }}"},
                {"name": kind, "value": "https://cdn.example/a"},
                {"name": "filename", "value": "a.pdf"},
                {"name": "caption", "value": "hi"},
            ]},
        },
    }


class TestMediaMigration(unittest.TestCase):
    def test_image_video_document(self):
        for kind in ("image", "video", "document"):
            new = migrate_media_node(_node(kind))
            p = new["parameters"]
            self.assertEqual(p["url"], MEDIA_TARGET_URL)
            names = {x["name"]: x["value"] for x in p["bodyParameters"]["parameters"]}
            self.assertEqual(names["message_type"], kind)
            self.assertEqual(names["media_url"], "https://cdn.example/a")
            self.assertNotIn("token", names)

    def test_text_node_unchanged(self):
        node = _node("image")
        node["parameters"]["url"] = "https://api.ultramsg.com/i/messages/chat"
        self.assertEqual(migrate_media_node(node), node)


if __name__ == "__main__":
    unittest.main()
