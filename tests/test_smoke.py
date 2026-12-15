# -*- coding: utf-8 -*-
"""webview-trust-lab 自动化冒烟测试。

只使用标准库 + cryptography（仅证书断言需要），不访问公网。
所有生成物写入临时目录，绝不污染仓库。
"""

from __future__ import annotations

import base64
import json
import plistlib
import os
import re
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LAN_DIR = ROOT / "lan"
if str(LAN_DIR) not in sys.path:
    sys.path.insert(0, str(LAN_DIR))

import site_config  # noqa: E402

from cryptography import x509  # noqa: E402
from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.x509.oid import ExtendedKeyUsageOID  # noqa: E402


def run_tool(*args: object) -> subprocess.CompletedProcess[str]:
    cmd = [sys.executable, *[str(a) for a in args]]
    result = subprocess.run(
        cmd,
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
    )
    if result.returncode != 0:
        raise AssertionError(
            "工具执行失败 (exit %s): %s\nstdout:\n%s\nstderr:\n%s"
            % (result.returncode, " ".join(cmd), result.stdout[-3000:], result.stderr[-3000:])
        )
    return result


def free_port(sock_type: int) -> int:
    sock = socket.socket(socket.AF_INET, sock_type)
    try:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])
    finally:
        sock.close()


def encode_name(name: str) -> bytes:
    return b"".join(bytes([len(part)]) + part.encode("ascii") for part in name.split(".")) + b"\x00"


def dns_query(port: int, name: str, qtype: int) -> bytes:
    transaction_id = int.from_bytes(os.urandom(2), "big")
    packet = (
        struct.pack(">HHHHHH", transaction_id, 0x0100, 1, 0, 0, 0)
        + encode_name(name)
        + struct.pack(">HH", qtype, 1)
    )
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(5)
    try:
        sock.sendto(packet, ("127.0.0.1", port))
        data, _ = sock.recvfrom(4096)
        return data
    finally:
        sock.close()


def skip_name(data: bytes, offset: int) -> int:
    while True:
        length = data[offset]
        if length == 0:
            return offset + 1
        if length & 0xC0 == 0xC0:
            return offset + 2
        offset += 1 + length


def parse_dns(data: bytes) -> dict[str, object]:
    _, flags, qdcount, ancount, _, _ = struct.unpack(">HHHHHH", data[:12])
    offset = 12
    for _ in range(qdcount):
        offset = skip_name(data, offset) + 4
    answers: list[str] = []
    for _ in range(ancount):
        offset = skip_name(data, offset)
        rtype, _rclass, _ttl, rdlength = struct.unpack(">HHIH", data[offset : offset + 10])
        offset += 10
        rdata = data[offset : offset + rdlength]
        offset += rdlength
        if rtype == 1 and rdlength == 4:
            answers.append(socket.inet_ntoa(rdata))
    return {
        "qr": (flags >> 15) & 1,
        "rcode": flags & 0xF,
        "ancount": ancount,
        "answers": answers,
    }


class DnsStub:
    """本地上游 DNS 桩：收到查询后返回 NOERROR / 空答案。"""

    def __init__(self) -> None:
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.port = int(self.sock.getsockname()[1])
        self.seen: list[bytes] = []
        self._stop = threading.Event()
        self.delay_next = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self.thread.start()

    def _run(self) -> None:
        self.sock.settimeout(0.2)
        while not self._stop.is_set():
            try:
                data, addr = self.sock.recvfrom(4096)
            except socket.timeout:
                continue
            except OSError:
                return
            self.seen.append(data)
            if len(data) < 12:
                continue
            if self.delay_next.is_set():
                self.delay_next.clear()
                # 模拟慢上游：用来验证主 DNS 循环不会被单个转发查询阻塞。
                time.sleep(1.2)
            # 保留 ID 与 Question，QR=1、RD=1、RA=1、AN/NS/AR=0。
            response = (
                data[:2]
                + b"\x81\x80"
                + data[4:6]
                + b"\x00\x00"
                + b"\x00\x00"
                + b"\x00\x00"
                + data[12:]
            )
            self.sock.sendto(response, addr)

    def close(self) -> None:
        self._stop.set()
        try:
            self.sock.close()
        finally:
            self.thread.join(timeout=2)


def raw_http(
    port: int,
    path: str = "/",
    host: str = "verify.example.test",
    tls: bool = False,
    cafile: Path | None = None,
    method: str = "GET",
    body: bytes = b"",
) -> tuple[int, dict[str, str], bytes]:
    raw = socket.create_connection(("127.0.0.1", port), timeout=8)
    sock: socket.socket = raw
    if tls:
        if cafile is None:
            raise ValueError("cafile required for TLS")
        context = ssl.create_default_context(cafile=str(cafile))
        sock = context.wrap_socket(raw, server_hostname=host)
    try:
        head = (
            "%s %s HTTP/1.1\r\nHost: %s\r\nUser-Agent: webview-trust-lab-tests\r\n"
            "Connection: close\r\n" % (method, path, host)
        )
        if method == "POST":
            head += "Content-Type: application/octet-stream\r\nContent-Length: %d\r\n" % len(body)
        sock.sendall(head.encode("ascii") + b"\r\n" + body)
        chunks: list[bytes] = []
        while True:
            chunk = sock.recv(65536)
            if not chunk:
                break
            chunks.append(chunk)
    finally:
        sock.close()
    data = b"".join(chunks)
    head, _, body = data.partition(b"\r\n\r\n")
    status_line = head.split(b"\r\n", 1)[0]
    status = int(status_line.split()[1])
    headers: dict[str, str] = {}
    for line in head.split(b"\r\n")[1:]:
        if b":" in line:
            key, value = line.split(b":", 1)
            headers[key.decode("ascii", "replace").lower()] = value.decode("ascii", "replace").strip()
    return status, headers, body


class LanLabSmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="webview-trust-lab-")
        cls.tmp = Path(cls._tmp.name)
        cls.certs = cls.tmp / "certs"
        cls.page = cls.tmp / "index.html"
        cls.log_path = cls.tmp / "server.log"

        run_tool("tools/make_certs.py", "--out-dir", cls.certs)
        run_tool(
            "tools/make_profile.py",
            "--ca", cls.certs / "ca.crt",
            "--out", cls.certs / "ca.mobileconfig",
        )
        run_tool(
            "tools/build_page.py",
            "--data", ROOT / "data.example.json",
            "--template", ROOT / "lan" / "index.template.html",
            "--out", cls.page,
            "--token-file", cls.tmp / ".edit_token",
        )
        cls.token = (cls.tmp / ".edit_token").read_text(encoding="utf-8").strip()

        cls.stub = DnsStub()
        cls.stub.start()
        cls.dns_port = free_port(socket.SOCK_DGRAM)
        cls.http_port = free_port(socket.SOCK_STREAM)
        cls.https_port = free_port(socket.SOCK_STREAM)
        while len({cls.dns_port, cls.http_port, cls.https_port}) < 3:
            cls.dns_port = free_port(socket.SOCK_DGRAM)
            cls.http_port = free_port(socket.SOCK_STREAM)
            cls.https_port = free_port(socket.SOCK_STREAM)

        cls._log_handle = open(cls.log_path, "w", encoding="utf-8")
        cls.server = subprocess.Popen(
            [
                sys.executable, "-u", str(ROOT / "lan" / "webview_lan.py"),
                "--host", "127.0.0.1",
                "--ip", "127.0.0.1",
                "--dns-port", str(cls.dns_port),
                "--http-port", str(cls.http_port),
                "--https-port", str(cls.https_port),
                "--page", str(cls.page),
                "--cert-dir", str(cls.certs),
                "--upstream", "127.0.0.1:%d" % cls.stub.port,
            ],
            cwd=str(ROOT),
            stdout=cls._log_handle,
            stderr=subprocess.STDOUT,
        )
        cls._wait_ready()

    @classmethod
    def _wait_ready(cls) -> None:
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if cls.server.poll() is not None:
                cls._log_handle.flush()
                log = cls.log_path.read_text(encoding="utf-8", errors="replace")
                raise AssertionError("服务提前退出 (exit %s):\n%s" % (cls.server.returncode, log[-4000:]))
            try:
                status, _, body = raw_http(cls.http_port, "/healthz")
                if status == 200 and body.strip().lower().startswith(b"ok"):
                    return
            except OSError:
                pass
            time.sleep(0.1)
        cls._log_handle.flush()
        log = cls.log_path.read_text(encoding="utf-8", errors="replace")
        raise AssertionError("服务 15 秒内未就绪:\n%s" % log[-4000:])

    @classmethod
    def tearDownClass(cls) -> None:
        if getattr(cls, "server", None) is not None:
            cls.server.terminate()
            try:
                cls.server.wait(timeout=8)
            except subprocess.TimeoutExpired:
                cls.server.kill()
                cls.server.wait(timeout=5)
        cls._log_handle.close()
        cls.stub.close()
        cls._tmp.cleanup()

    # ---------- 证书与描述文件 ----------

    def test_certificate_chain(self) -> None:
        ca = x509.load_pem_x509_certificate((self.certs / "ca.crt").read_bytes())
        leaf = x509.load_pem_x509_certificate((self.certs / "web.crt").read_bytes())

        self.assertEqual(leaf.issuer, ca.subject)
        try:
            basic = ca.extensions.get_extension_for_class(x509.BasicConstraints).value
            self.assertTrue(basic.ca)
        except x509.ExtensionNotFound:
            self.fail("CA 证书缺少 BasicConstraints")

        lifetime = leaf.not_valid_after_utc - leaf.not_valid_before_utc
        self.assertLessEqual(lifetime, timedelta(days=397, seconds=1))

        san = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        dns_names = set(san.get_values_for_type(x509.DNSName))
        self.assertEqual(dns_names, set(site_config.LAB_DOMAINS))

        eku = leaf.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
        self.assertIn(ExtendedKeyUsageOID.SERVER_AUTH, eku)

        private_key = serialization.load_pem_private_key(
            (self.certs / "web.key").read_bytes(), password=None
        )
        self.assertEqual(
            private_key.public_key().public_numbers(),
            leaf.public_key().public_numbers(),
        )

    def test_profile_contains_only_ca(self) -> None:
        profile_path = self.certs / "ca.mobileconfig"
        raw = profile_path.read_bytes()
        marker = b"-----BEGIN " + b"PRIVATE KEY-----"
        self.assertNotIn(marker, raw)
        payload = plistlib.loads(raw)
        contents = payload.get("PayloadContent") or []
        self.assertEqual(len(contents), 1)
        item = contents[0]
        self.assertEqual(item.get("PayloadType"), "com.apple.security.root")
        ca = x509.load_pem_x509_certificate((self.certs / "ca.crt").read_bytes())
        self.assertEqual(
            item["PayloadContent"],
            ca.public_bytes(serialization.Encoding.DER),
        )

    # ---------- 页面构建 ----------

    def test_page_build_from_example_data(self) -> None:
        page = self.page.read_text(encoding="utf-8")
        self.assertIn("WebView Trust Lab", page)
        self.assertNotIn("__DATA_JSON__", page)
        self.assertNotIn("__EDIT_TOKEN__", page)
        self.assertRegex(self.token, r"^[0-9a-f]{16}$")
        self.assertIn(self.token, page)
        self.assertIsNone(re.search(r"(?<!\d)\d{17}[\dXx](?!\d)", page))

    def test_page_build_escapes_injected_data(self) -> None:
        data = json.loads((ROOT / "data.example.json").read_text(encoding="utf-8"))
        data["name"] = "</script><script>window.__xss_probe=1</script>"
        data["school"] = "A&B<C>"
        data_path = self.tmp / "injected.json"
        out_path = self.tmp / "injected.html"
        data_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        result = run_tool(
            "tools/build_page.py",
            "--data", data_path,
            "--template", ROOT / "lan" / "index.template.html",
            "--out", out_path,
            "--token", "0011223344556677",
        )
        page = out_path.read_text(encoding="utf-8")
        self.assertNotIn("</script><script>window.__xss_probe", page)
        self.assertIn(r"\u003c/script\u003e\u003cscript\u003ewindow.__xss_probe", page)
        self.assertIn(r"\u0026", page)
        self.assertIn("0011223344556677", page)
        self.assertIn("?k=0011223344556677", result.stdout)

    # ---------- DNS ----------

    def test_dns_hijack_answers_all_configured_domains(self) -> None:
        for name in site_config.LAB_DOMAINS:
            with self.subTest(name=name, qtype="A"):
                result = parse_dns(dns_query(self.dns_port, name, 1))
                self.assertEqual(result["qr"], 1)
                self.assertEqual(result["rcode"], 0)
                self.assertEqual(result["answers"], ["127.0.0.1"])
            with self.subTest(name=name, qtype="AAAA"):
                result = parse_dns(dns_query(self.dns_port, name, 28))
                self.assertEqual(result["qr"], 1)
                self.assertEqual(result["rcode"], 0)
                self.assertEqual(result["ancount"], 0)

    def test_dns_forwards_other_domains_to_upstream(self) -> None:
        before = len(self.stub.seen)
        result = parse_dns(dns_query(self.dns_port, "forward.example.invalid", 1))
        self.assertEqual(result["qr"], 1)
        self.assertEqual(result["rcode"], 0)
        self.assertEqual(result["ancount"], 0)
        self.assertGreater(len(self.stub.seen), before, "未命中域名没有被转发到上游桩")

    def test_dns_slow_forward_does_not_block_hits(self) -> None:
        """慢上游只应拖住自己的转发线程，命中域名必须立即返回。"""
        self.stub.delay_next.set()
        slow = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        slow.settimeout(6)
        try:
            transaction_id = int.from_bytes(os.urandom(2), "big")
            packet = (
                struct.pack(">HHHHHH", transaction_id, 0x0100, 1, 0, 0, 0)
                + encode_name("slow.example.invalid")
                + struct.pack(">HH", 1, 1)
            )
            slow.sendto(packet, ("127.0.0.1", self.dns_port))
            time.sleep(0.05)

            started = time.monotonic()
            hit = parse_dns(dns_query(self.dns_port, site_config.LAB_DOMAINS[0], 1))
            elapsed = time.monotonic() - started
            self.assertEqual(hit["answers"], ["127.0.0.1"])
            self.assertLess(elapsed, 0.6, "命中查询被慢上游阻塞了")

            forwarded, _ = slow.recvfrom(65535)
            self.assertEqual(parse_dns(forwarded)["qr"], 1)
        finally:
            slow.close()

    # ---------- HTTP / HTTPS ----------

    def test_http_endpoints(self) -> None:
        status, _, body = raw_http(self.http_port, "/healthz")
        self.assertEqual(status, 200)
        self.assertTrue(body.strip().lower().startswith(b"ok"))

        status, headers, body = raw_http(self.http_port, "/ca.mobileconfig")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("content-type"), "application/x-apple-aspen-config")
        self.assertEqual(body, (self.certs / "ca.mobileconfig").read_bytes())

        status, headers, body = raw_http(self.http_port, "/ca.crt")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("content-type"), "application/x-x509-ca-cert")
        self.assertEqual(body, (self.certs / "ca.crt").read_bytes())

        status, _, _ = raw_http(self.http_port, "/favicon.ico")
        self.assertEqual(status, 204)

        status, _, body = raw_http(self.http_port, "/")
        self.assertEqual(status, 200)
        self.assertIn("WebView Trust Lab", body.decode("utf-8", "replace"))

        status, headers, body = raw_http(self.http_port, "/", method="HEAD")
        self.assertEqual(status, 200)
        self.assertIn("content-length", headers)
        self.assertEqual(body, b"", "HEAD 响应不应带 body")

        status, _, body = raw_http(
            self.http_port, "/healthz", method="POST", body=b'{"probe":1}'
        )
        self.assertEqual(status, 200)
        self.assertEqual(body.strip().lower(), b"ok")

    def test_page_requires_lab_host(self) -> None:
        # 直接按 IP 访问页面会被拒绝；证书/描述文件/健康检查仍可按 IP 下载
        status, _, _ = raw_http(self.http_port, "/", host="192.168.50.10")
        self.assertEqual(status, 421)
        status, _, _ = raw_http(self.http_port, "/", host="verify.example.test.evil.test")
        self.assertEqual(status, 421)
        status, _, _ = raw_http(self.http_port, "/ca.crt", host="192.168.50.10")
        self.assertEqual(status, 200)

    def test_https_chain_and_page(self) -> None:
        status, headers, body = raw_http(
            self.https_port, "/", tls=True, cafile=self.certs / "ca.crt"
        )
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("content-type"), "text/html; charset=utf-8")
        self.assertIn("WebView Trust Lab", body.decode("utf-8", "replace"))

        status, _, _ = raw_http(
            self.https_port, "/healthz", tls=True, cafile=self.certs / "ca.crt"
        )
        self.assertEqual(status, 200)

    def test_https_rejects_wrong_hostname(self) -> None:
        context = ssl.create_default_context(cafile=str(self.certs / "ca.crt"))
        raw = socket.create_connection(("127.0.0.1", self.https_port), timeout=8)
        try:
            with self.assertRaises(ssl.SSLCertVerificationError):
                context.wrap_socket(raw, server_hostname="not-in-cert.example")
        finally:
            raw.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
