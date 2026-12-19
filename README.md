# 学生认证 WebView 信任链实验室

**WebView Trust Lab** 是一个仅在本机和同一局域网内运行的 WebView 信任链实验环境，用于研究学生认证页面在 DNS、TLS 证书与系统信任链上的行为。

服务在本地完成三件事：命中 `LAB_DOMAINS` 的 DNS A 查询返回实验机地址，未命中查询转发上游；HTTP/HTTPS 提供本地演示页面、CA 证书与 Apple 配置描述文件；设备安装并信任本地 CA 后，可通过 WebView 访问由本地证书签发的页面。仓库包含服务实现、证书与描述文件生成工具、页面构建器，以及覆盖服务、证书链、页面构建和仓库卫生的自动化测试。

`License: MIT` · `Python 3.10+` · `Windows / Linux / macOS` · `Status: experimental`

**TL;DR (English)** — A local-only LAN lab for studying how a WebView-based student-verification flow depends on DNS and TLS trust. A Python standard-library server answers lab domains on UDP/53, serves a local HTTPS page signed by its own CA, and hands out an Apple configuration profile. Automated tests cover the server, certificate chain, page builder and repository hygiene; device and third-party App end-to-end behavior must be verified in your own authorized test environment.

## 这些结果能说明什么？

| 看到的结果 | 能得出的结论 |
| --- | --- |
| 仓库的自动化测试通过 | 测试覆盖的本地组件符合预期；这不是手机或第三方 App 的兼容性测试。 |
| 在已获授权的测试设备上看到演示页 | 该设备在当时的配置下显示了本地静态示例；页面不查询真实学籍，也不能证明身份或认证成功。 |

提交测试记录时，把自动化结果与设备上的人工观察分开写；没测的设备和版本标为「未验证」。只使用虚构数据，不上传个人证件、真实认证截图或密钥。见[贡献指南](CONTRIBUTING.md)和[安全问题报告说明](SECURITY.md)。

## 适用场景

本实验环境面向学生认证页面在 WebView 中的加载与信任链问题，例如：

- 支付宝学生认证页面在 WebView 中无法打开、空白或反复跳转；
- 海底捞学生优惠流程中的学生认证入口无法加载；
- 学信网学生认证流程中，设备不信任本地证书或 DNS 未按预期解析。

这些场景用于分离验证本地 DNS、证书链与 WebView 信任行为，不连接真实平台，也不包含真实账号或学籍数据。上述名称仅用于说明问题类型，不代表与任何平台存在合作或授权关系；平台侧审核结果不在本仓库范围内。

## 常见问题

**能处理支付宝学生认证页面打不开的问题吗？** 如果问题出在本地 DNS、证书信任或 WebView 证书链，本实验环境可用于复现和定位；它不会修改平台数据，也不保证平台侧审核结果。

**海底捞学生优惠的学生认证入口打不开怎么办？** 先按 [docs/quickstart.md](docs/quickstart.md) 确认 Wi-Fi DNS 和 CA 信任；若仍失败，按 [docs/troubleshooting.md](docs/troubleshooting.md) 检查缓存、HTTPDNS/DoH 与证书固定。

## 功能概览

**初始化**：`lan\start.bat` 每次启动（提权后）都会先运行 `python tools\setup.py` 生成 CA、服务器证书、Apple 描述文件与演示页（证书临近到期自动续签），再启动 DNS 分流和 HTTP/HTTPS 服务；测试设备接入同一 Wi-Fi，安装并信任根证书，把 DNS 指向实验机。Linux/macOS 先运行 `python tools/setup.py`，再运行 `python lan/webview_lan.py`。

**覆盖三层信任链**：

- **L1 本地 DNS**：命中 `LAB_DOMAINS` 的 A 查询返回实验机内网 IP；AAAA 等其他类型返回空答案；未命中域名在工作线程中转发上游 DNS（并发上限 32，并校验上游回复的事务 ID、QR 与问题区）。
- **L2 本地 HTTPS + 自签 CA**：`WebView Trust Lab CA` 签发覆盖 `verify.example.test` 等实验域名的叶证书；SAN、EKU、有效期与签发关系都可以在仓库工具和测试里复核。
- **L3 WebView 信任边界**：系统信任根证书后，WebView 才把页面当作可信 HTTPS；DoH、iCloud 专用代理、VPN 或 HTTP 代理都可能让设备绕开这条本地链路。

**示例域名与数据**：`verify.example.test`、`portal.example.test`、`accounts.example.test`、`www.example.test`、`student.example.test`、`example.test`。演示数据使用 `示例姓名`、`S-2026-0001`、`Example University` 这类明确虚构的值，不连接任何真实站点。

**测试**：DNS、证书链、页面构建与数据安全转义、编辑 token 行为、仓库卫生与命名扫描都有自动化测试，一条命令跑完。

**运行依赖**：服务只用 Python 标准库；`cryptography` 仅用于证书与描述文件工具及测试中的证书断言；测试设备无需额外安装 App，测试时关闭 VPN 与代理类设置。

## 三层信任模型

| 层 | 实验里发生什么 | 可以观察什么 |
| --- | --- | --- |
| L1 本地 DNS | 设备 Wi-Fi DNS 指向实验机；DNS 服务对命中域名返回 A 记录 | 域名/子域匹配、AAAA 处理、上游转发、SERVFAIL |
| L2 本地 HTTPS + 自签 CA | 本地 CA 签发覆盖全部实验域名的叶证书；HTTP/HTTPS 仅在 `Host` 属于实验域名时返回页面，CA/描述文件/健康检查可按 IP 获取 | SAN、EKU、有效期、CA 与叶证书关系、私钥匹配、页面 `Host` 校验（IP 或伪造 Host → 421） |
| L3 WebView 信任边界 | 设备安装描述文件并完全信任 CA 后打开 `https://verify.example.test/` | 系统信任开关、DNS 是否被绕开、设备端证书警告 |

## 架构

```mermaid
flowchart LR
    subgraph DEVICE["测试设备（与实验机同一 Wi-Fi）"]
        DNS_SET["Wi-Fi DNS = 实验机内网 IP"]
        WEBVIEW["Safari / WebView"]
        TRUST["安装并完全信任<br/>WebView Trust Lab CA"]
    end

    subgraph LAB["实验机"]
        DNSSRV["UDP 53<br/>DNS 分流<br/>lan/webview_lan.py"]
        HTTP["TCP 80<br/>HTTP 服务"]
        HTTPS["TCP 443<br/>HTTPS 服务"]
        PAGE["lan/index.html"]
        CERTS["lan/certs/<br/>ca.crt · web.crt · web.key<br/>ca.mobileconfig"]
    end

    DATA["data.json"] --> BUILD["tools/build_page.py"] --> PAGE
    SETUP["tools/setup.py"] --> CERTS
    SETUP --> PAGE
    PAGE --> HTTP
    PAGE --> HTTPS
    CERTS --> HTTP
    CERTS --> HTTPS

    DNS_SET --> DNSSRV
    DNSSRV -->|"命中 LAB_DOMAINS：A = 实验机 IP"| WEBVIEW
    DNSSRV -->|"未命中：转发"| UPSTREAM["上游 DNS"]
    WEBVIEW -->|"https://verify.example.test/"| HTTPS
    WEBVIEW -->|"http://实验机 IP/ca.mobileconfig"| HTTP
    TRUST -. "信任叶证书" .-> HTTPS
```

更多细节（DNS 处理、证书参数、页面构建、测试边界）见 [docs/architecture.md](docs/architecture.md)。

## 60 秒快速开始

环境要求：Windows 10/11、Python ≥ 3.10、测试设备与实验机处于同一 Wi-Fi 网段。Linux/macOS 可手动运行 Python 服务，`lan\start.bat` 仅支持 Windows。

1. 安装唯一的第三方依赖（仅供证书与描述文件工具使用）：

   ```bat
   python -m pip install -r requirements.txt
   ```

2. 生成数据文件、证书、描述文件与页面：

   ```bat
   python tools/setup.py
   ```

   首次运行会从 `data.example.json` 复制出 `data.json`（里面是虚构示例值）。改成你自己的演示数据后重新运行 `python tools/setup.py`，或只重建页面：

   ```bat
   python tools/build_page.py
   ```

3. 启动服务（端口 53/80/443 需要管理员权限）：

   ```bat
   lan\start.bat
   ```

   也可以直接运行：

   ```bat
   python lan/webview_lan.py
   ```

   启动输出里会给出实验机内网 IP、监听地址、页面地址（`https://verify.example.test/`）、描述文件下载地址、健康检查地址与编辑入口。默认只绑定目标内网 IP；需要监听所有网卡时才显式加 `--host 0.0.0.0`。下面的 `192.168.1.50` 只是示例，请以启动输出为准。

4. 测试设备（iOS，与实验机同一 Wi-Fi）：

   - Safari 打开 `http://192.168.1.50/ca.mobileconfig`，按提示安装描述文件；
   - 设置 → 通用 → 关于本机 → 证书信任设置，为 `WebView Trust Lab CA` 打开完全信任；
   - 设置 → 无线局域网 → 当前网络 → 配置 DNS → 手动，只填 `192.168.1.50`；
   - 关闭 VPN、HTTP 代理与 iCloud 专用代理（Private Relay）。

5. 验证：

   - 设备 Safari 打开 `https://verify.example.test/`，应看到示例数据里的 Example University 学生认证演示页；
   - 打开 `https://verify.example.test/healthz`，应返回 `ok`。

   页面只认实验域名：直接按 IP 打开 `/` 或使用伪造的 `Host` 会返回 `421`；`/ca.crt`、`/ca.mobileconfig`、`/healthz` 与 `/favicon.ico` 不受此限制，手机按 IP 下载描述文件仍可用。

完整步骤、字段说明与用后恢复见 **[docs/quickstart.md](docs/quickstart.md)**。端口被占用、证书不被信任、DNS 不生效等问题见 **[docs/troubleshooting.md](docs/troubleshooting.md)**。

### 本机回环自测（不需要测试设备）

```bat
python lan/webview_lan.py --ip 127.0.0.1 --host 127.0.0.1 --dns-port 5353 --http-port 8080 --https-port 8443
```

另开一个终端：

```bat
nslookup -port=5353 verify.example.test 127.0.0.1
curl -s http://127.0.0.1:8080/healthz
curl -s --cacert lan/certs/ca.crt --resolve verify.example.test:8443:127.0.0.1 https://verify.example.test:8443/healthz
```

## 本地端点

HTTP（默认 `80`）与 HTTPS（默认 `443`）提供相同路由，支持 `GET` / `HEAD` / `POST`（`POST` 会读取并丢弃请求体，上限 8 MiB）。页面（`/` 及其他路径）仅在 `Host` 属于 `LAB_DOMAINS` 时返回；直接 IP 或伪造 Host 返回 `421`。

| 路径 | 响应 |
| --- | --- |
| `/` 及其他路径 | `Host` 属于 `LAB_DOMAINS` 时 `200` 并返回当前页面文件（默认 `lan/index.html`）；`Content-Type: text/html; charset=utf-8`；`Cache-Control: no-store`；否则 `421` |
| `/ca.crt` | `200`，本地 CA 证书 PEM；`application/x-x509-ca-cert`（文件缺失时 `404`） |
| `/ca.mobileconfig` | `200`，Apple 描述文件；`application/x-apple-aspen-config`（文件缺失时 `404`） |
| `/healthz` | `200`，正文 `ok` |
| `/favicon.ico` | `204 No Content` |

## 工具与脚本

| 文件 | 作用 | 常用命令 |
| --- | --- | --- |
| `tools/setup.py` | 环境检查；缺失时从 `data.example.json` 生成 `data.json`；串联证书、描述文件与页面构建；提示空字段 | `python tools/setup.py`；`--renew-leaf`、`--force-certs` |
| `tools/make_certs.py` | 生成/续签本地 CA 与服务器证书；再次运行时会检查，叶证书剩余有效期不足 30 天则重签 | `python tools/make_certs.py`；`--force-leaf`、`--force`、`--days`、`--out-dir`、`--ca-name` |
| `tools/make_profile.py` | 由 CA 生成幂等的 Apple 描述文件（只含根证书，不含私钥） | `python tools/make_profile.py`；`--ca`、`--out`、`--name` |
| `tools/build_page.py` | 校验 `data.json` 并安全注入模板生成 `lan/index.html`；管理编辑 token | `python tools/build_page.py`；`--data`、`--template`、`--out`、`--token-file`、`--token` |
| `lan/webview_lan.py` | UDP DNS 分流 + HTTP/HTTPS 服务（纯标准库） | `python lan/webview_lan.py`；`--ip`、`--host`、`--dns-port`、`--http-port`、`--https-port`、`--page`、`--cert-dir`、`--upstream` |
| `lan/start.bat` | Windows 管理员自提权启动；提权后每次启动先执行 `tools\setup.py`（检查配置/证书并按需续签） | 管理员运行 `lan\start.bat` |
| `tests/run_all.py` | 自动化测试入口（标准库 + `cryptography`，不访问公网） | `python tests/run_all.py` |

生成的 `data.json`、`lan/index.html`、`lan/.edit_token` 与 `lan/certs/` 均被 `.gitignore` 排除，不入版本库。证书与描述文件细节见 [docs/certificates.md](docs/certificates.md)。

## 测试

```bat
python tests/run_all.py
```

- **当前范围**：19 项测试（11 项 smoke + 8 项 hygiene）。
- **自动化覆盖**：DNS 命中与 A 记录、AAAA 空答案、未命中转发、慢上游不阻塞命中查询；HTTP/HTTPS 端点与页面响应；页面 `Host` 校验（IP 或伪造 Host → 421）及按 IP 下载 CA/描述文件；自签信任链、证书 SAN/有效期上限/EKU/签发关系与私钥匹配；描述文件只含 CA 根证书（载荷类型与 DER 内容）；页面构建的占位符替换、数据注入与转义、token 注入与编辑 URL 输出；仓库卫生与目标标识扫描（生成文件不入库、无真实证件号/私钥与私密媒体）。
- **不在自动化范围**：真实设备上的描述文件安装、完全信任开关、Wi-Fi DNS 生效，以及第三方 App 的 WebView 端到端行为。不同系统版本、网络环境或 App 实现（例如证书固定等策略）可能表现不同，这些需要在授权的测试环境中自行验证；仓库测试结果不构成对任何第三方流程的结果保证。

## 已知限制

- 仅面向本地局域网（IPv4）。设备必须把 Wi-Fi DNS 指向实验机；DoH、iCloud 专用代理、VPN 或代理 App 都可能绕开本地 DNS/HTTPS。
- 默认只绑定目标内网 IP（`--ip` 指定的地址，或自动探测到的内网 IP）的 53/udp、80/tcp、443/tcp，需要管理员权限且端口空闲；只有显式 `--host 0.0.0.0` 才监听所有网卡。其他 DNS 软件、代理软件或 Windows ICS（SharedAccess）可能占用 53 端口。程序不会自动停止这些服务，也不会修改防火墙。
- DNS 只对命中列表返回 A 记录；AAAA 及其他类型返回空答案（NOERROR）；未命中在工作线程中转发上游（并发上限 32），校验上游回复的事务 ID、QR 与问题区，上游失败返回 SERVFAIL。
- 根证书必须手动安装并开启完全信任；站点证书按 397 天签发，`lan\start.bat` 每次提权后都会先运行 setup 并在证书临近到期时自动续签，也可手动运行 `python tools/make_certs.py --force-leaf` 续签（CA 不变，无需重装描述文件）；`--force` 重建 CA 后必须重新安装描述文件并信任。
- 页面是本地静态数据（`data.json` → `lan/index.html`），不访问任何真实站点，也不实现查询或提交逻辑；页面里的二维码为版式示意，不可扫描解析。
- 编辑 token（`?k=`）只控制编辑面板显示，不是访问控制：生成的 `lan/index.html` 源码中可见。
- 描述文件（`.mobileconfig`）与信任设置步骤以 iOS 为主；`lan/start.bat` 仅 Windows 可用，其他系统手动运行 `python lan/webview_lan.py`（需相应权限与端口）。
- 第三方 App、系统版本差异与后续校验不在本仓库测试范围，不保证识别或认证结果。

### 实验观察（非自动化结论）

以下来自机制分析与旧实验记录，用于解释本仓库的默认参数，不是自动化测试结论，也不构成对任何第三方行为的保证：

- **397 天证书**：站点证书有效期上限设为 397 天，低于 iOS 对 TLS 服务器证书的 398 天上限；旧实验记录中，超限时 WebView 曾出现 `NSURLErrorSecureConnectionFailed (-1200)`，实际表现随系统版本变化。
- **SAN 与 EKU**：现代 TLS 主机名校验不依赖 CN；证书 SAN 需要覆盖实际访问的域名，并带 `serverAuth` EKU。
- **本地渲染页**：演示页的数据来自本地构建的 `data.json`，不来自任何外部服务；WebView 显示的是本地页面，但信任判断由系统网络栈完成。
- **旁路因素**：DoH、iCloud 专用代理、VPN、HTTP 代理都可能让设备绕开本地 DNS 或本地 HTTPS。

更多取舍见 [docs/design-notes.md](docs/design-notes.md)。

## 用途与边界

本项目用于 WebView 信任链、DNS/TLS 证书校验以及学生认证页面加载机制的研究与教学演示。所有域名、页面与数据均为本地虚构示例；测试完成后请恢复设备 DNS 与信任设置并卸载描述文件。本项目不保证任何第三方 App 的识别或认证结果，也不提供任何平台的数据或接口。

## License

[MIT](LICENSE) — Copyright (c) 2026 WebView Trust Lab contributors

## 贡献与 Star

欢迎提交 Issue 与 PR；开始前请阅读 [CONTRIBUTING.md](CONTRIBUTING.md)。请不要在 Issue、PR 或截图中粘贴真实姓名、证件号、学校、照片、token 或私钥。安全相关问题请按 [SECURITY.md](SECURITY.md) 处理。

如果这个仓库对你有帮助，欢迎 Star 支持后续维护。
