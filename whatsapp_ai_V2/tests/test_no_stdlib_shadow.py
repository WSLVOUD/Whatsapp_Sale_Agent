"""回归测试：api/ 目录里不允许出现与标准库同名的模块。

背景：uvicorn 会把自己的 app 目录 / 运行目录放进 sys.path。
一旦 api/ 下存在 email.py 这类与标准库同名的文件，
`from email.utils import formatdate`（uvicorn.server 的导入）就会命中
api/email.py，触发 "partially initialized module 'email'" 的循环导入，
整个服务起不来。见 docs 里的启动报错修复记录。
"""
import sys
import unittest
from pathlib import Path

_API_DIR = Path(__file__).resolve().parents[1] / "api"


class TestNoStdlibShadow(unittest.TestCase):
    def test_api_modules_do_not_shadow_stdlib(self):
        shadowing = sorted(
            p.stem
            for p in _API_DIR.glob("*.py")
            if p.stem != "__init__" and p.stem in sys.stdlib_module_names
        )
        self.assertEqual(
            shadowing,
            [],
            f"api/ 下存在与标准库同名的模块，一旦 api/ 进入 sys.path 就会覆盖标准库：{shadowing}",
        )


if __name__ == "__main__":
    unittest.main()
