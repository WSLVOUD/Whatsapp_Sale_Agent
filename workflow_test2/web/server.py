"""
遗留的独立静态文件服务器（仅兼容旧部署）。
正常启动请从项目目录运行: uvicorn app:app --reload --port 6003
"""
import http.server
import socketserver
import os
from config.settings import load_settings
import sys
from pathlib import Path

# ---- 配置 ----
PORT = load_settings().misc.frontend_port
BIND_HOST = "0.0.0.0"  # 公网开放

# 前端文件目录（本脚本在 web/ 下，前端文件在 web/frontend/）
FRONTEND_DIR = Path(__file__).resolve().parent / "frontend"

if not FRONTEND_DIR.exists():
    print(f"[错误] 前端目录不存在: {FRONTEND_DIR}")
    sys.exit(1)

os.chdir(str(FRONTEND_DIR))
print(f"前端服务器启动:")
print(f"  监听地址: {BIND_HOST}:{PORT}")
print(f"  服务目录: {FRONTEND_DIR}")
print(f"  按 Ctrl+C 停止")


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    """简单的静态文件处理器，减少日志噪音"""

    def log_message(self, format, *args):
        # 简洁日志格式: IP - 请求信息
        msg = format % args
        print(f"{self.client_address[0]} - {msg}")

    def end_headers(self):
        # 添加缓存控制
        self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
        super().end_headers()


if __name__ == "__main__":
    with socketserver.ThreadingTCPServer((BIND_HOST, PORT), QuietHandler) as httpd:
        httpd.allow_reuse_address = True
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\n前端服务器已停止")
