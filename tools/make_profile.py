#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""根据根证书 ca.crt 生成 Apple 配置描述文件（.mobileconfig）。

用法：
  python tools/make_profile.py [--ca lan/certs/ca.crt]
                               [--out lan/certs/ca.mobileconfig]
                               [--name "WebView Trust Lab CA"]

描述文件只包含根证书（PayloadType=com.apple.security.root），不含任何私钥。
UUID 由根证书 DER 的 SHA-256 派生，同一 CA 重复运行输出稳定；内容不变时
不会重写文件。

仅用于授权安全研究与测试。
"""

import argparse
import hashlib
import plistlib
import ssl
import sys
import uuid
from pathlib import Path

sys.dont_write_bytecode = True

TOOLS_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = TOOLS_DIR.parent
LAN_DIR = PROJECT_ROOT / "lan"
if str(LAN_DIR) not in sys.path:
    sys.path.insert(0, str(LAN_DIR))
import site_config  # noqa: E402

UUID_NAMESPACE = uuid.UUID("9c5b7f6e-4f0d-5a3a-9a2e-6c1d8b7f0e21")


def log(message):
    print(message, flush=True)


def _load_ca_der(path):
    pem_text = path.read_text(encoding="ascii", errors="strict")
    if "-----BEGIN CERTIFICATE-----" not in pem_text:
        raise ValueError("文件不是 PEM 格式的证书")
    der = ssl.PEM_cert_to_DER_cert(pem_text)
    if not der:
        raise ValueError("证书内容为空")
    return der


def build_profile(ca_der, name, digest_hex):
    profile_uuid = str(uuid.uuid5(UUID_NAMESPACE, "webview-trust-lab:profile:" + digest_hex)).upper()
    cert_uuid = str(uuid.uuid5(UUID_NAMESPACE, "webview-trust-lab:root-ca:" + digest_hex)).upper()
    identifier_suffix = digest_hex[:16]

    cert_payload = {
        "PayloadType": "com.apple.security.root",
        "PayloadVersion": 1,
        "PayloadIdentifier": "test.webviewtrust.lab.root-ca." + identifier_suffix,
        "PayloadUUID": cert_uuid,
        "PayloadDisplayName": name,
        "PayloadDescription": "WebView Trust Lab 本地实验根证书（仅用于授权安全研究与测试）",
        "PayloadCertificateFileName": "ca.crt",
        "PayloadContent": ca_der,
    }
    profile = {
        "PayloadType": "Configuration",
        "PayloadVersion": 1,
        "PayloadIdentifier": "test.webviewtrust.lab.profile." + identifier_suffix,
        "PayloadUUID": profile_uuid,
        "PayloadDisplayName": name,
        "PayloadDescription": "WebView Trust Lab 本地实验根证书（仅用于授权安全研究与测试）",
        "PayloadOrganization": "WebView Trust Lab",
        "PayloadRemovalDisallowed": False,
        "PayloadContent": [cert_payload],
    }
    return plistlib.dumps(profile, fmt=plistlib.FMT_XML, sort_keys=True)


def build_parser():
    parser = argparse.ArgumentParser(
        description="生成包含本地实验根证书的 Apple 描述文件（仅用于授权安全研究与测试）"
    )
    parser.add_argument("--ca", default=str(site_config.CA_CERT_FILE), help="根证书路径（默认 lan/certs/ca.crt）")
    parser.add_argument("--out", default=str(site_config.PROFILE_FILE), help="输出描述文件路径（默认 lan/certs/ca.mobileconfig）")
    parser.add_argument("--name", default=site_config.CA_NAME, help="描述文件显示名称（默认 %s）" % site_config.CA_NAME)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)

    ca_path = Path(args.ca).expanduser()
    if not ca_path.is_absolute():
        ca_path = (Path.cwd() / ca_path).resolve()
    out_path = Path(args.out).expanduser()
    if not out_path.is_absolute():
        out_path = (Path.cwd() / out_path).resolve()

    if not ca_path.is_file():
        log("[错误] 未找到根证书：%s" % ca_path)
        log("请先运行 python tools/make_certs.py 生成证书。")
        return 1

    try:
        ca_der = _load_ca_der(ca_path)
    except Exception as exc:
        log("[错误] 无法读取根证书 %s：%s" % (ca_path, exc))
        return 1

    digest_hex = hashlib.sha256(ca_der).hexdigest()
    try:
        profile_bytes = build_profile(ca_der, args.name, digest_hex)
    except Exception as exc:
        log("[错误] 生成描述文件内容失败：%s: %s" % (type(exc).__name__, exc))
        return 1

    try:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        if out_path.is_file() and out_path.read_bytes() == profile_bytes:
            log("[描述文件] 已是最新，未重写：%s" % out_path)
            return 0
        out_path.write_bytes(profile_bytes)
    except OSError as exc:
        log("[错误] 无法写入描述文件 %s：%s" % (out_path, exc))
        return 1

    log("[描述文件] 已生成：%s（包含 1 个根证书，不含任何私钥；共 %d 字节）" % (out_path, len(profile_bytes)))
    log("            iPhone 上的安装与信任步骤见 docs/quickstart.md。")
    return 0


if __name__ == "__main__":
    try:
        code = main()
    except SystemExit:
        raise
    except Exception as exc:
        print("[错误] 运行失败：%s: %s" % (type(exc).__name__, exc), flush=True)
        code = 1
    sys.exit(code)
