#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成本地实验用根证书（CA）与服务端证书（web.crt / web.key）。

用法：
  python tools/make_certs.py [--out-dir lan/certs] [--force] [--force-leaf]
                             [--days 397] [--ca-name "WebView Trust Lab CA"]

首次运行生成 CA（RSA 3072，默认 3650 天）与服务器证书（RSA 2048，
SAN 覆盖 site_config.LAB_DOMAINS 全部域名，有效期最多 397 天）。
再次运行默认复用已有 CA 与仍有效的服务器证书；--force-leaf 只重签服务器
证书，--force 重建 CA 并自动重签服务器证书。

仅用于授权安全研究与测试。
"""

import argparse
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.dont_write_bytecode = True

TOOLS_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = TOOLS_DIR.parent
LAN_DIR = PROJECT_ROOT / "lan"
if str(LAN_DIR) not in sys.path:
    sys.path.insert(0, str(LAN_DIR))
import site_config  # noqa: E402

MAX_LEAF_DAYS = site_config.LEAF_DAYS


def log(message):
    print(message, flush=True)


def _fmt_time(dt):
    return dt.strftime("%Y-%m-%d %H:%M UTC")


def _cert_times(cert):
    """返回证书的 (not_before, not_after)，统一为 UTC aware datetime。"""
    nb = getattr(cert, "not_valid_before_utc", None)
    na = getattr(cert, "not_valid_after_utc", None)
    if nb is None:
        nb = cert.not_valid_before.replace(tzinfo=timezone.utc)
    if na is None:
        na = cert.not_valid_after.replace(tzinfo=timezone.utc)
    return nb, na


def _chmod_private(path):
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _load_pem_cert(path, x509):
    return x509.load_pem_x509_certificate(path.read_bytes())


def _load_private_key(path, serialization):
    return serialization.load_pem_private_key(path.read_bytes(), password=None)


def _key_matches(cert, key, serialization):
    cert_pub = cert.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    key_pub = key.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    return cert_pub == key_pub


def _is_ca_cert(cert, x509):
    try:
        ext = cert.extensions.get_extension_for_class(x509.BasicConstraints)
    except x509.ExtensionNotFound:
        return False
    return bool(ext.value.ca)


def _check_ca(ca_crt_path, ca_key_path, now, x509, serialization):
    """检查已有 CA 是否可用，返回 (cert, key, reason)。reason 为空表示可用。"""
    if not ca_crt_path.is_file() or not ca_key_path.is_file():
        return None, None, "缺少 ca.crt 或 ca.key"
    try:
        ca_cert = _load_pem_cert(ca_crt_path, x509)
        ca_key = _load_private_key(ca_key_path, serialization)
    except Exception as exc:
        return None, None, "无法读取现有 CA（%s）" % type(exc).__name__
    if not _is_ca_cert(ca_cert, x509):
        return None, None, "现有 ca.crt 不是 CA 证书"
    nb, na = _cert_times(ca_cert)
    if now < nb or now >= na:
        return None, None, "现有 CA 不在有效期内"
    if not _key_matches(ca_cert, ca_key, serialization):
        return None, None, "ca.crt 与 ca.key 不匹配"
    return ca_cert, ca_key, ""


def _leaf_is_usable(web_crt_path, web_key_path, ca_cert, now, x509, serialization, padding, hashes):
    """已有服务器证书是否仍可复用（签名、密钥、有效期、SAN 全部校验）。"""
    if not web_crt_path.is_file() or not web_key_path.is_file():
        return False, "缺少 web.crt 或 web.key"
    try:
        leaf = _load_pem_cert(web_crt_path, x509)
        leaf_key = _load_private_key(web_key_path, serialization)
    except Exception as exc:
        return False, "无法读取现有服务器证书（%s）" % type(exc).__name__
    if not _key_matches(leaf, leaf_key, serialization):
        return False, "web.crt 与 web.key 不匹配"
    try:
        ca_cert.public_key().verify(
            leaf.signature,
            leaf.tbs_certificate_bytes,
            padding.PKCS1v15(),
            leaf.signature_hash_algorithm,
        )
    except Exception:
        return False, "web.crt 不是由当前 CA 签发"
    nb, na = _cert_times(leaf)
    if now < nb or now >= na:
        return False, "web.crt 不在有效期内"
    remaining_days = (na - now).total_seconds() / 86400.0
    if remaining_days <= site_config.LEAF_RENEW_DAYS:
        return False, "web.crt 剩余有效期不足 %d 天" % site_config.LEAF_RENEW_DAYS
    try:
        san = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        names = set(san.get_values_for_type(x509.DNSName))
    except Exception:
        return False, "web.crt 缺少 SAN"
    if not set(site_config.LAB_DOMAINS).issubset(names):
        return False, "web.crt 的 SAN 未覆盖全部 LAB_DOMAINS"
    return True, ""


def _build_ca(ca_name, now, x509, rsa, hashes, serialization, NameOID):
    ca_key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    not_before = now - timedelta(hours=1)
    not_after = not_before + timedelta(days=site_config.CA_DAYS)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, ca_name)])
    builder = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(not_before)
        .not_valid_after(not_after)
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=False,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
    )
    ca_cert = builder.sign(private_key=ca_key, algorithm=hashes.SHA256())
    return ca_cert, ca_key, not_before, not_after


def _build_leaf(ca_cert, ca_key, days, now, x509, rsa, hashes, serialization, NameOID, ExtendedKeyUsageOID):
    leaf_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    not_before = now - timedelta(hours=1)
    not_after = not_before + timedelta(days=days)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, site_config.LEAF_CN)])
    san = x509.SubjectAlternativeName([x509.DNSName(name) for name in site_config.LAB_DOMAINS])
    builder = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(ca_cert.subject)
        .public_key(leaf_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(not_before)
        .not_valid_after(not_after)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=True,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),
            critical=False,
        )
        .add_extension(san, critical=False)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(leaf_key.public_key()), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
    )
    leaf_cert = builder.sign(private_key=ca_key, algorithm=hashes.SHA256())
    return leaf_cert, leaf_key, not_before, not_after


def _write_cert(path, cert, serialization):
    path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))


def _write_key(path, key, serialization):
    path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    _chmod_private(path)


def _portable_x509():
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding, rsa
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
    return x509, rsa, hashes, serialization, padding, NameOID, ExtendedKeyUsageOID


def build_parser():
    parser = argparse.ArgumentParser(
        description="生成本地实验用根证书与服务端证书（仅用于授权安全研究与测试）"
    )
    parser.add_argument("--out-dir", default=str(site_config.CERT_DIR), help="证书输出目录（默认 lan/certs）")
    parser.add_argument("--force", action="store_true", help="强制重建 CA 并重签服务器证书")
    parser.add_argument("--force-leaf", action="store_true", help="只强制重签服务器证书（复用现有 CA）")
    parser.add_argument("--days", type=int, default=site_config.LEAF_DAYS, help="服务器证书有效期天数（上限 397，默认 397）")
    parser.add_argument("--ca-name", default=site_config.CA_NAME, help="CA 证书 Common Name（默认 %s）" % site_config.CA_NAME)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.days < 1:
        log("[错误] --days 必须至少为 1 天。")
        return 2
    days = args.days
    if days > MAX_LEAF_DAYS:
        log("[提示] --days=%d 超过上限，已按 %d 天处理。" % (days, MAX_LEAF_DAYS))
        days = MAX_LEAF_DAYS

    try:
        x509, rsa, hashes, serialization, padding, NameOID, ExtendedKeyUsageOID = _portable_x509()
    except ImportError:
        log("[错误] 缺少 cryptography 依赖。请先运行：python -m pip install -r requirements.txt")
        return 1

    out_dir = Path(args.out_dir).expanduser()
    if not out_dir.is_absolute():
        out_dir = (Path.cwd() / out_dir).resolve()
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        log("[错误] 无法创建证书目录 %s：%s" % (out_dir, exc))
        return 1

    ca_crt_path = out_dir / "ca.crt"
    ca_key_path = out_dir / "ca.key"
    web_crt_path = out_dir / "web.crt"
    web_key_path = out_dir / "web.key"
    now = datetime.now(timezone.utc)

    ca_cert = ca_key = None
    ca_reason = ""
    if not args.force:
        ca_cert, ca_key, ca_reason = _check_ca(ca_crt_path, ca_key_path, now, x509, serialization)

    rebuild_ca = args.force or ca_cert is None
    rebuild_leaf = args.force or args.force_leaf or rebuild_ca

    if rebuild_ca:
        if ca_cert is None and not args.force and ca_reason:
            if ca_reason.startswith("缺少"):
                log("[提示] 未找到已有 CA（%s），将生成新的 CA 与服务器证书。" % ca_reason)
            else:
                log("[提示] 现有 CA 不可用：%s。将重新生成 CA 与服务器证书。" % ca_reason)
        try:
            ca_cert, ca_key, ca_nb, ca_na = _build_ca(args.ca_name, now, x509, rsa, hashes, serialization, NameOID)
            _write_cert(ca_crt_path, ca_cert, serialization)
            _write_key(ca_key_path, ca_key, serialization)
        except Exception as exc:
            log("[错误] 生成 CA 失败：%s: %s" % (type(exc).__name__, exc))
            return 1
        log("[证书] 已生成 CA：%s（CN=%s，有效期 %s 至 %s，共 %d 天）" % (
            ca_crt_path, args.ca_name, _fmt_time(ca_nb), _fmt_time(ca_na), site_config.CA_DAYS))
    else:
        ca_nb, ca_na = _cert_times(ca_cert)
        log("[证书] 复用已有 CA：%s（CN=%s，有效期至 %s）" % (
            ca_crt_path, args.ca_name, _fmt_time(ca_na)))

    if not rebuild_leaf and ca_cert is not None:
        usable, reason = _leaf_is_usable(
            web_crt_path, web_key_path, ca_cert, now, x509, serialization, padding, hashes
        )
        if usable:
            leaf_cert = _load_pem_cert(web_crt_path, x509)
            leaf_nb, leaf_na = _cert_times(leaf_cert)
            remaining = max(0, int((leaf_na - now).total_seconds() // 86400))
            log("[证书] 跳过：web.crt 仍有效（剩余约 %d 天，有效期至 %s）。" % (remaining, _fmt_time(leaf_na)))
            log("        如需强制重新签发，请运行：python tools/make_certs.py --force-leaf")
            return 0
        log("[提示] 将重签服务器证书：%s。" % reason)
        rebuild_leaf = True

    if rebuild_leaf:
        try:
            leaf_cert, leaf_key, leaf_nb, leaf_na = _build_leaf(
                ca_cert, ca_key, days, now, x509, rsa, hashes, serialization, NameOID, ExtendedKeyUsageOID
            )
            _write_cert(web_crt_path, leaf_cert, serialization)
            _write_key(web_key_path, leaf_key, serialization)
        except Exception as exc:
            log("[错误] 生成服务器证书失败：%s: %s" % (type(exc).__name__, exc))
            return 1
        log("[证书] 已生成服务器证书：%s（CN=%s，SAN=%d 项（与 LAB_DOMAINS 一致），有效期 %s 至 %s，共 %d 天）" % (
            web_crt_path, site_config.LEAF_CN, len(site_config.LAB_DOMAINS),
            _fmt_time(leaf_nb), _fmt_time(leaf_na), days))

    if rebuild_ca:
        log("[提示] 已重建 CA：请重新生成描述文件（python tools/make_profile.py），")
        log("        并在 iPhone 上删除旧描述文件、重新安装信任新根证书。")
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
