#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""WebView Trust Lab 本地实验服务（纯标准库）。

在本地同时提供：
  * UDP DNS：命中 site_config.LAB_DOMAINS 时返回 A=TARGET_IP；AAAA 等其他类型
    返回空答案（NOERROR）；未命中的域名转发给上游 DNS；
  * HTTP/HTTPS：返回本地页面、根证书、Apple 描述文件与健康检查。

用法：
  python lan/webview_lan.py [--ip IP] [--host BIND] [--dns-port N] [--http-port N]
                         [--https-port N] [--page PATH] [--cert-dir DIR]
                         [--upstream HOST:PORT]

默认只绑定目标内网 IP 的 53/udp、80/tcp、443/tcp（通常需要管理员权限）。
仅用于授权安全研究与测试。
"""

import argparse
import errno
import ipaddress
import os
import socket
import socketserver
import ssl
import struct
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

LAN_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = LAN_DIR.parent
if str(LAN_DIR) not in sys.path:
    sys.path.insert(0, str(LAN_DIR))
import site_config  # noqa: E402

DEFAULT_PAGE = PROJECT_ROOT / "lan" / "index.html"
DEFAULT_CERT_DIR = Path(site_config.CERT_DIR)
UPSTREAM_TIMEOUT = 2.0
MAX_POST_BODY = 8 * 1024 * 1024
MAX_FORWARD_INFLIGHT = 32
_FORWARD_SLOTS = threading.BoundedSemaphore(MAX_FORWARD_INFLIGHT)


# ------------------------------ 通用辅助 ------------------------------

def log(message):
    print(message, flush=True)


def _close_quietly(obj):
    try:
        obj.close()
    except Exception:
        pass


def _port_arg(value):
    try:
        port = int(value)
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError("端口必须是整数")
    if not (1 <= port <= 65535):
        raise argparse.ArgumentTypeError("端口必须在 1-65535 之间")
    return port


def detect_lan_ip():
    """探测本机内网 IP；失败时回退 127.0.0.1。

    UDP connect 不会发送数据包，不依赖外网可达。
    """
    try:
        upstream_host, upstream_port = site_config.DEFAULT_UPSTREAM
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect((upstream_host, upstream_port))
            ip = sock.getsockname()[0]
        ipaddress.IPv4Address(ip)
        if not ip.startswith("0."):
            return ip
    except (OSError, ValueError):
        pass
    return "127.0.0.1"


def parse_upstream(value):
    text = (value or "").strip()
    if not text:
        raise ValueError("--upstream 不能为空，格式应为 HOST:PORT（例如 223.5.5.5:53）。")
    port = 53
    if ":" in text:
        host, port_text = text.rsplit(":", 1)
        try:
            port = int(port_text)
        except ValueError:
            raise ValueError("--upstream 格式应为 HOST:PORT（例如 223.5.5.5:53）。")
    else:
        host = text
    host = host.strip()
    if not host or not (1 <= port <= 65535):
        raise ValueError("--upstream 格式应为 HOST:PORT（例如 223.5.5.5:53）。")
    return (host, port)


def _read_optional(path):
    try:
        return path.read_bytes()
    except OSError:
        return None


def _read_edit_token(path):
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    token = "".join(ch for ch in text.strip() if ch.isprintable() and not ch.isspace())
    return token[:256] or None


# ------------------------------ DNS 协议 ------------------------------

def parse_qname(data, off):
    """解析 DNS 名称，返回 (name, next_offset_after_name)。"""
    labels = []
    jumped = False
    end_offset = None
    jumps = 0
    while True:
        if off >= len(data):
            raise ValueError("qname out of range")
        length = data[off]
        if length == 0:
            return ".".join(labels), (end_offset if jumped else off + 1)
        if (length & 0xC0) == 0xC0:
            if off + 1 >= len(data):
                raise ValueError("compressed pointer out of range")
            pointer = ((length & 0x3F) << 8) | data[off + 1]
            if not jumped:
                end_offset = off + 2
            off = pointer
            jumped = True
            jumps += 1
            if jumps > 16:
                raise ValueError("compression loop")
            continue
        if length & 0xC0:
            raise ValueError("bad label type")
        off += 1
        if off + length > len(data):
            raise ValueError("label out of range")
        labels.append(data[off:off + length].decode("ascii", "ignore"))
        off += length


def parse_query(data):
    """解析单问题标准查询，返回 (qname, qtype, qclass, qend, opcode, rd, request_flags)。"""
    if len(data) < 12:
        raise ValueError("short dns message")
    _tid, flags, qdcount, _an, _ns, _ar = struct.unpack("!HHHHHH", data[:12])
    if flags & 0x8000:
        raise ValueError("not a query")
    if qdcount != 1:
        raise ValueError("unsupported question count")
    qname, off = parse_qname(data, 12)
    if off + 4 > len(data):
        raise ValueError("truncated question")
    qtype, qclass = struct.unpack("!HH", data[off:off + 4])
    qend = off + 4
    opcode = (flags >> 11) & 0x0F
    rd = flags & 0x0100
    return qname, qtype, qclass, qend, opcode, rd, flags


def encode_qname(name):
    out = bytearray()
    for label in name.rstrip(".").split("."):
        raw = label.encode("ascii", "ignore")
        if not raw:
            continue
        out.append(len(raw))
        out.extend(raw)
    out.append(0)
    return bytes(out)


def build_hit_response(data, qend, qname, qtype, qclass, target_ip, rd):
    """命中 HIJACK：A 查询返回 TARGET_IP，其余类型返回 NOERROR 空答案。"""
    tid = data[:2]
    flags = 0x8000 | rd | 0x0400 | 0x0080  # QR, RD(复制), AA, RA；rcode=0
    question = data[12:qend]
    if qtype == 1 and qclass == 1:
        answer = encode_qname(qname) + struct.pack("!HHIH", 1, 1, 60, 4) + socket.inet_aton(target_ip)
        header = tid + struct.pack("!HHHHH", flags, 1, 1, 0, 0)
        return header + question + answer
    header = tid + struct.pack("!HHHHH", flags, 1, 0, 0, 0)
    return header + question


def build_servfail_response(data, qend, rd):
    tid = data[:2]
    flags = 0x8000 | rd | 0x0080 | 2  # QR, RD(复制), RA, rcode=SERVFAIL
    question = data[12:qend]
    header = tid + struct.pack("!HHHHH", flags, 1, 0, 0, 0)
    return header + question


def _valid_upstream_reply(query, response, query_qend):
    """校验上游回复的事务 ID、QR 与问题区，避免错配/伪造回复。"""
    if len(response) < 12 or response[:2] != query[:2]:
        return False
    if not (struct.unpack("!H", response[2:4])[0] & 0x8000):
        return False
    if struct.unpack("!H", response[4:6])[0] != 1:
        return False
    try:
        query_name, _ = parse_qname(query, 12)
        reply_name, reply_qend = parse_qname(response, 12)
    except (ValueError, struct.error):
        return False
    if query_name.lower().rstrip(".") != reply_name.lower().rstrip("."):
        return False
    if len(response) < reply_qend + 4:
        return False
    return response[reply_qend:reply_qend + 4] == query[query_qend - 4:query_qend]


def is_hijack_target(qname):
    q = qname.lower().rstrip(".")
    if not q:
        return False
    return any(q == h or q.endswith("." + h) for h in site_config.LAB_DOMAINS)


def _forward_dns_query(sock, data, addr, qname, qtype, qend, rd, upstream):
    """在工作线程里转发非实验域名，避免慢上游阻塞实验域名命中查询。"""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as upstream_sock:
            upstream_sock.settimeout(UPSTREAM_TIMEOUT)
            upstream_sock.connect(upstream)
            upstream_sock.send(data)
            deadline = time.monotonic() + UPSTREAM_TIMEOUT
            response = None
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                upstream_sock.settimeout(remaining)
                try:
                    candidate = upstream_sock.recv(65535)
                except socket.timeout:
                    break
                if _valid_upstream_reply(data, candidate, qend):
                    response = candidate
                    break
            if response is None:
                raise OSError("invalid upstream response")
        sock.sendto(response, addr)
        log("[dns] %s type=%d -> 转发上游" % (qname, qtype))
    except OSError:
        try:
            sock.sendto(build_servfail_response(data, qend, rd), addr)
        except OSError:
            return
        log("[dns] %s type=%d -> 上游失败，返回 SERVFAIL" % (qname, qtype))
    finally:
        _FORWARD_SLOTS.release()


def handle_dns_query(sock, data, addr, target_ip, upstream):
    try:
        qname, qtype, qclass, qend, opcode, rd, _flags = parse_query(data)
    except (ValueError, struct.error):
        return

    q = qname.lower().rstrip(".")

    if opcode == 0 and is_hijack_target(q):
        try:
            response = build_hit_response(data, qend, qname, qtype, qclass, target_ip, rd)
            sock.sendto(response, addr)
        except OSError:
            return
        if qtype == 1 and qclass == 1:
            log("[dns] %s type=A -> %s" % (q, target_ip))
        else:
            log("[dns] %s type=%d -> 空答案(NOERROR)" % (q, qtype))
        return

    # 未命中：在工作线程中转发，限制并发；上游超时/异常时返回 SERVFAIL。
    if not _FORWARD_SLOTS.acquire(blocking=False):
        try:
            sock.sendto(build_servfail_response(data, qend, rd), addr)
        except OSError:
            pass
        return
    try:
        threading.Thread(
            target=_forward_dns_query,
            args=(sock, data, addr, q, qtype, qend, rd, upstream),
            name="lab-dns-fwd",
            daemon=True,
        ).start()
    except RuntimeError:
        _FORWARD_SLOTS.release()
        try:
            sock.sendto(build_servfail_response(data, qend, rd), addr)
        except OSError:
            pass


def dns_loop(sock, target_ip, upstream, stop_event):
    while not stop_event.is_set():
        try:
            data, addr = sock.recvfrom(65535)
        except socket.timeout:
            continue
        except OSError:
            if stop_event.is_set():
                break
            continue
        try:
            handle_dns_query(sock, data, addr, target_ip, upstream)
        except Exception as exc:  # 单个查询异常不影响整个 DNS 服务
            log("[dns] 处理查询出错：%s" % type(exc).__name__)


# ------------------------------ HTTP/HTTPS ------------------------------

def make_handler(page_bytes, ca_bytes, profile_bytes):
    class LabHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "webview-trust-lab"
        sys_version = ""
        timeout = 30

        def log_message(self, format, *args):
            # 禁用默认 stderr 访问日志；由 _route 打印精简日志（不含查询串）
            return

        def _send(self, code, body=b"", content_type=None):
            self.send_response(code)
            if content_type:
                self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if self.command != "HEAD" and body:
                self.wfile.write(body)

        def _drain_upload(self):
            raw_length = self.headers.get("Content-Length")
            if not raw_length:
                return
            try:
                length = int(raw_length)
            except (TypeError, ValueError):
                self.close_connection = True
                return
            if length <= 0:
                return
            if length > MAX_POST_BODY:
                length = MAX_POST_BODY
                self.close_connection = True
            remaining = length
            while remaining > 0:
                chunk = self.rfile.read(min(65536, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)

        def _route(self):
            try:
                path = urlsplit(self.path).path
            except ValueError:
                path = "/"
            log("[web] %s %s" % (self.command, path))
            if path not in ("/ca.crt", "/ca.mobileconfig", "/healthz", "/favicon.ico") \
                    and not self._host_is_lab():
                self._send(421, b"Use a lab hostname (for example verify.example.test).\n",
                           "text/plain; charset=utf-8")
                return
            if path == "/ca.crt":
                if ca_bytes is None:
                    self._send(404, b"ca.crt not found\n", "text/plain; charset=utf-8")
                else:
                    self._send(200, ca_bytes, "application/x-x509-ca-cert")
                return
            if path == "/ca.mobileconfig":
                if profile_bytes is None:
                    self._send(404, b"ca.mobileconfig not found\n", "text/plain; charset=utf-8")
                else:
                    self._send(200, profile_bytes, "application/x-apple-aspen-config")
                return
            if path == "/healthz":
                self._send(200, b"ok", "text/plain; charset=utf-8")
                return
            if path == "/favicon.ico":
                self._send(204, b"")
                return
            self._send(200, page_bytes, "text/html; charset=utf-8")

        def _host_is_lab(self):
            host = (self.headers.get("Host") or "").strip().lower()
            if host.startswith("["):
                end = host.find("]")
                host = host[1:end] if end != -1 else ""
            elif ":" in host:
                host = host.rsplit(":", 1)[0]
            host = host.rstrip(".")
            if not host:
                return False
            return any(host == d or host.endswith("." + d) for d in site_config.LAB_DOMAINS)

        def do_GET(self):
            self._route()

        def do_HEAD(self):
            self._route()

        def do_POST(self):
            self._drain_upload()
            self._route()

    return LabHandler


class LabHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    # Windows 上 SO_REUSEADDR 会掩盖端口冲突，因此不启用；POSIX 上允许快速重启
    allow_reuse_address = (os.name != "nt")

    def __init__(self, server_address, handler_class, ssl_context=None):
        self.ssl_context = ssl_context
        super().__init__(server_address, handler_class)

    def server_bind(self):
        # 跳过 HTTPServer.server_bind 里的 socket.getfqdn()：避免反向 DNS 解析卡住
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name = "webview-trust-lab"
        self.server_port = port

    def get_request(self):
        sock, addr = super().get_request()
        if self.ssl_context is not None:
            try:
                # 延迟握手到请求处理线程，避免慢连接阻塞 accept 循环
                sock = self.ssl_context.wrap_socket(
                    sock, server_side=True, do_handshake_on_connect=False
                )
            except Exception:
                _close_quietly(sock)
                raise
        return sock, addr

    def handle_error(self, request, client_address):
        # 自定义连接异常只打印一行，绝不输出 traceback
        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionResetError, BrokenPipeError, ConnectionAbortedError, TimeoutError)):
            return
        host = client_address[0] if client_address else "?"
        if isinstance(exc, ssl.SSLError):
            log("[web] TLS 连接失败（%s）：%s" % (host, type(exc).__name__))
            return
        log("[web] 请求处理异常（%s）：%s" % (host, type(exc).__name__))


def build_ssl_context(cert_path, key_path):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(certfile=str(cert_path), keyfile=str(key_path))
    return context


# ------------------------------ 启动 / 退出 ------------------------------

def _print_bind_error(service, host, port, proto, exc, port_option):
    winerror = getattr(exc, "winerror", None)
    err_no = getattr(exc, "errno", None)
    if winerror in (10013, 10048) or err_no in (errno.EACCES, errno.EADDRINUSE, 10013, 10048):
        reason = "端口已被占用，或当前用户权限不足"
    else:
        reason = "%s: %s" % (type(exc).__name__, exc)
    log("[错误] 无法绑定 %s 端口 %s:%s/%s：%s。" % (service, host, port, proto, reason))
    if service == "DNS":
        log("        常见占用者：Clash/mihomo、Windows ICS（SharedAccess）等占用 53/udp 的程序。")
    log("        请以管理员身份（Windows）或 root 权限运行；关闭占用该端口的程序；")
    log("        或临时用 %s 指定其他端口（高端口仅用于本机测试，手机端需使用标准端口）。" % port_option)


def print_startup(args, target_ip, edit_token, has_ca, has_profile):
    http_base = "http://%s%s" % (
        target_ip, "" if args.http_port == 80 else ":%d" % args.http_port
    )
    https_authority = "verify.example.test%s" % (
        "" if args.https_port == 443 else ":%d" % args.https_port
    )
    dns_cmd = "nslookup %sverify.example.test %s" % (
        "" if args.dns_port == 53 else "-port=%d " % args.dns_port, target_ip
    )
    curl_cmd = "curl -sk https://%s/ --resolve verify.example.test:%d:%s" % (
        https_authority, args.https_port, target_ip
    )
    log("=" * 64)
    log(" WebView Trust Lab 本地实验服务已启动（仅用于授权安全研究与测试）")
    log("=" * 64)
    log(" 内网 IP（TARGET_IP） : %s" % target_ip)
    log(" 手机 Wi-Fi DNS 应填  : %s" % target_ip)
    log(" DNS   监听 : %s:%d/udp" % (args.host, args.dns_port))
    log(" HTTP  监听 : %s:%d/tcp" % (args.host, args.http_port))
    log(" HTTPS 监听 : %s:%d/tcp" % (args.host, args.https_port))
    log(" 页面       : https://%s/   （请用实验域名；直接 IP 访问页面会返回 421）" % https_authority)
    log(" 根证书下载 : %s/ca.crt%s" % (http_base, "" if has_ca else "  [缺失]"))
    log(" 描述文件   : %s/ca.mobileconfig%s" % (http_base, "" if has_profile else "  [缺失]"))
    log(" 健康检查   : %s/healthz" % http_base)
    if edit_token:
        log(" 编辑入口   : https://verify.example.test/?k=%s" % edit_token)
    log(" 测试命令：")
    log("   %s" % dns_cmd)
    log("   %s" % curl_cmd)
    log("   curl -s %s/healthz" % http_base)
    log(" 按 Ctrl+C 停止服务")
    log("=" * 64)


def build_parser():
    upstream_default = "%s:%d" % site_config.DEFAULT_UPSTREAM
    parser = argparse.ArgumentParser(
        description="WebView Trust Lab 本地 DNS + HTTP/HTTPS 实验服务（仅用于授权安全研究与测试）"
    )
    parser.add_argument("--ip", default=None, help="DNS 命中时返回的 IPv4 地址（默认自动探测内网 IP，失败回退 127.0.0.1）")
    parser.add_argument(
        "--host", default=None,
        help="监听地址（默认：--ip 指定的目标内网 IP；需要所有网卡时才用 0.0.0.0）",
    )
    parser.add_argument("--dns-port", type=_port_arg, default=53, help="DNS UDP 端口（默认 53）")
    parser.add_argument("--http-port", type=_port_arg, default=80, help="HTTP 端口（默认 80）")
    parser.add_argument("--https-port", type=_port_arg, default=443, help="HTTPS 端口（默认 443）")
    parser.add_argument("--page", default=None, help="页面文件路径（默认 lan/index.html）")
    parser.add_argument("--cert-dir", default=None, help="证书目录（默认 lan/certs）")
    parser.add_argument("--upstream", default=upstream_default, help="上游 DNS，格式 HOST:PORT（默认 %s）" % upstream_default)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)

    target_ip = args.ip if args.ip else detect_lan_ip()
    try:
        ipaddress.IPv4Address(target_ip)
    except ValueError:
        log("[错误] --ip 必须是有效的 IPv4 地址：%s" % target_ip)
        return 1
    if args.host is None:
        args.host = target_ip

    try:
        upstream = parse_upstream(args.upstream)
    except ValueError as exc:
        log("[错误] %s" % exc)
        return 1
    try:
        upstream = (socket.gethostbyname(upstream[0]), upstream[1])
    except OSError as exc:
        log("[错误] 无法解析上游 DNS 主机 %s：%s" % (upstream[0], exc))
        return 1

    page_path = Path(args.page).expanduser() if args.page else DEFAULT_PAGE
    cert_dir = Path(args.cert_dir).expanduser() if args.cert_dir else DEFAULT_CERT_DIR
    if not page_path.is_absolute():
        page_path = (Path.cwd() / page_path).resolve()
    if not cert_dir.is_absolute():
        cert_dir = (Path.cwd() / cert_dir).resolve()

    web_crt = cert_dir / "web.crt"
    web_key = cert_dir / "web.key"
    ca_crt = cert_dir / "ca.crt"
    profile_path = cert_dir / "ca.mobileconfig"

    missing = [p for p in (page_path, web_crt, web_key) if not p.is_file()]
    if missing:
        log("[错误] 缺少启动所需文件：")
        for path in missing:
            log("  - %s" % path)
        log("请先运行 python tools/setup.py")
        return 1

    try:
        page_bytes = page_path.read_bytes()
    except OSError as exc:
        log("[错误] 无法读取页面文件 %s：%s" % (page_path, exc))
        return 1

    ca_bytes = _read_optional(ca_crt)
    profile_bytes = _read_optional(profile_path)
    if ca_bytes is None:
        log("[提示] 未找到根证书 %s，/ca.crt 将返回 404；可运行 python tools/make_certs.py。" % ca_crt)
    if profile_bytes is None:
        log("[提示] 未找到描述文件 %s，/ca.mobileconfig 将返回 404；可运行 python tools/make_profile.py。" % profile_path)
    edit_token = _read_edit_token(page_path.parent / ".edit_token")

    try:
        ssl_context = build_ssl_context(web_crt, web_key)
    except Exception as exc:
        log("[错误] 无法加载 HTTPS 证书或私钥（%s / %s）：%s: %s" % (web_crt, web_key, type(exc).__name__, exc))
        log("请重新运行 python tools/setup.py 生成有效证书。")
        return 1

    handler = make_handler(page_bytes, ca_bytes, profile_bytes)

    dns_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        dns_sock.bind((args.host, args.dns_port))
    except OSError as exc:
        _close_quietly(dns_sock)
        _print_bind_error("DNS", args.host, args.dns_port, "udp", exc, "--dns-port")
        return 1

    try:
        httpd = LabHTTPServer((args.host, args.http_port), handler)
    except OSError as exc:
        _close_quietly(dns_sock)
        _print_bind_error("HTTP", args.host, args.http_port, "tcp", exc, "--http-port")
        return 1

    try:
        httpsd = LabHTTPServer((args.host, args.https_port), handler, ssl_context=ssl_context)
    except OSError as exc:
        _close_quietly(dns_sock)
        try:
            httpd.server_close()
        except Exception:
            pass
        _print_bind_error("HTTPS", args.host, args.https_port, "tcp", exc, "--https-port")
        return 1

    dns_sock.settimeout(0.5)
    stop_event = threading.Event()
    threads = [
        threading.Thread(
            target=dns_loop, args=(dns_sock, target_ip, upstream, stop_event),
            name="lab-dns", daemon=True,
        ),
        threading.Thread(
            target=httpd.serve_forever, kwargs={"poll_interval": 0.5},
            name="lab-http", daemon=True,
        ),
        threading.Thread(
            target=httpsd.serve_forever, kwargs={"poll_interval": 0.5},
            name="lab-https", daemon=True,
        ),
    ]
    for thread in threads:
        thread.start()

    print_startup(args, target_ip, edit_token, ca_bytes is not None, profile_bytes is not None)

    try:
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        log("\n收到 Ctrl+C，正在停止服务……")
    finally:
        stop_event.set()
        _close_quietly(dns_sock)
        for server in (httpd, httpsd):
            try:
                server.shutdown()
            except Exception:
                pass
            try:
                server.server_close()
            except Exception:
                pass
        for thread in threads:
            thread.join(timeout=1.0)
    log("服务已停止。")
    return 0


if __name__ == "__main__":
    try:
        exit_code = main()
    except KeyboardInterrupt:
        print("\n已停止。", flush=True)
        exit_code = 0
    except SystemExit:
        raise
    except Exception as exc:
        print("[错误] 运行失败：%s: %s" % (type(exc).__name__, exc), flush=True)
        exit_code = 1
    sys.exit(exit_code)
