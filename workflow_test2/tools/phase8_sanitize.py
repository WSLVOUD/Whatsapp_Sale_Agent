"""Phase 8 Batch 2 §7.5：生成脱敏工作流包（不改生产 JSON）。"""
import json
import pathlib
import re

SRC = pathlib.Path("n8n_workflow")
OUT = pathlib.Path("deploy/phase8/sanitized")
OUT.mkdir(parents=True, exist_ok=True)

TOKEN_RE = re.compile(r"[A-Za-z0-9]{20,}")
# 文本里内嵌的 `token=xxx` / `"token": "xxx"` 形态（Phase 21：不再写死具体 Token）
TOKEN_IN_TEXT_RE = re.compile(r"(token[\"'=:\s]{1,4})([A-Za-z0-9]{12,})", re.I)
SECRET_KEYS = {"token", "ultramsg_token", "api_key", "apikey", "password"}


def clean(value):
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if k.lower() in SECRET_KEYS and isinstance(v, str) and v.strip():
                out[k] = "<REDACTED>"
            else:
                out[k] = clean(v)
        return out
    if isinstance(value, list):
        return [clean(v) for v in value]
    if isinstance(value, str):
        text = value.replace("81.70.25.72", "<PRODUCTION_HOST>")
        text = TOKEN_IN_TEXT_RE.sub(r"\1<REDACTED>", text)
        return text
    return value


count = 0
for f in sorted(SRC.glob("*.json")):
    wf = json.loads(f.read_text(encoding="utf-8"))
    wf = clean(wf)
    (OUT / f.name).write_text(json.dumps(wf, ensure_ascii=False, indent=2),
                              encoding="utf-8")
    count += 1
print(f"sanitized {count} workflows -> {OUT}")
