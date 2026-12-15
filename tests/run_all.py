# -*- coding: utf-8 -*-
"""webview-trust-lab 测试入口：只跑本地、临时目录、无公网。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

MODULES = ["test_smoke", "test_repo_hygiene"]


def main() -> int:
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    for module in MODULES:
        suite.addTests(loader.loadTestsFromName(module))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    print()
    if result.wasSuccessful():
        print("[PASS] 全部测试通过：%d 项" % result.testsRun)
        return 0
    print("[FAIL] 失败 %d 项" % (len(result.failures) + len(result.errors)))
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
