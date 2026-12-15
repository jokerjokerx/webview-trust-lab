# -*- coding: utf-8 -*-
"""WebView Trust Lab 共享配置。

所有路径均由本文件位置推导到项目根目录，不包含任何机器特定的绝对路径。
"""

from pathlib import Path

# 本地 DNS 演示域名列表（精确匹配或子域匹配）。
# 使用 RFC 2606 保留的 example.test 域，不对应任何真实站点。
LAB_DOMAINS = [
    "verify.example.test", "portal.example.test", "accounts.example.test",
    "www.example.test", "student.example.test", "example.test",
]

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LAN_DIR = PROJECT_ROOT / "lan"

# 默认证书目录：lan/certs（相对项目根目录）
CERT_DIR = LAN_DIR / "certs"

# 常用运行时文件（相对项目根目录）
DATA_FILE = PROJECT_ROOT / "data.json"
DATA_EXAMPLE_FILE = PROJECT_ROOT / "data.example.json"
INDEX_TEMPLATE = LAN_DIR / "index.template.html"
INDEX_HTML = LAN_DIR / "index.html"
EDIT_TOKEN_FILE = LAN_DIR / ".edit_token"
CA_CERT_FILE = CERT_DIR / "ca.crt"
CA_KEY_FILE = CERT_DIR / "ca.key"
WEB_CERT_FILE = CERT_DIR / "web.crt"
WEB_KEY_FILE = CERT_DIR / "web.key"
PROFILE_FILE = CERT_DIR / "ca.mobileconfig"

DEFAULT_UPSTREAM = ("223.5.5.5", 53)
LEAF_CN = "verify.example.test"
LEAF_DAYS = 397
CA_DAYS = 3650
CA_NAME = "WebView Trust Lab CA"

# 站点证书剩余有效期低于该天数时自动重签
LEAF_RENEW_DAYS = 30
