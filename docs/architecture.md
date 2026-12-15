# 架构与数据流

本文说明「学生认证 WebView 信任链实验室」的组件、数据流与边界。项目只演示本地 DNS、自签 CA 与 WebView 的信任链边界，不提供任何平台的认证绕过能力或结果保证。

## 组件总览

| 组件 | 路径 | 职责 |
| --- | --- | --- |
| 共享配置 | `lan/site_config.py` | 推导项目路径；集中定义 `LAB_DOMAINS`、CA 名称、叶证书 CN、有效期与运行时文件路径 |
| 本地服务 | `lan/webview_lan.py` | UDP DNS 分流 + HTTP/HTTPS 页面与证书/描述文件分发（仅标准库） |
| 页面模板 | `lan/index.template.html` | 演示页模板，包含 `__DATA_JSON__` 与 `__EDIT_TOKEN__` 两个占位符 |
| 示例数据 | `data.example.json` | 固定虚构示例值的公开示例（不含真实个人信息） |
| 初始化 | `tools/setup.py` | 检查环境，生成 `data.json`，依次调用证书、描述文件与页面构建工具 |
| 证书工具 | `tools/make_certs.py` | 生成/复用本地 CA，签发/续签服务器证书 |
| 描述文件工具 | `tools/make_profile.py` | 由 CA 生成 Apple 描述文件（仅根证书） |
| 页面构建 | `tools/build_page.py` | 校验 `data.json`，安全注入模板，管理编辑 token |
| 测试 | `tests/run_all.py` | 本地自动化测试入口，不访问公网、不污染仓库 |
| Windows 启动器 | `lan/start.bat` | 按需请求管理员权限；提权后每次启动先运行 `tools/setup.py`（检查配置/证书并按需续签），再启动服务 |

运行时生成的文件统一被 `.gitignore` 排除：`data.json`、`lan/index.html`、`lan/.edit_token`、`lan/certs/`（保留 `.gitkeep`）。

## L1：本地 DNS

代码位置：`lan/webview_lan.py` 的 DNS 协议解析、`handle_dns_query` 与 `dns_loop`。

- 默认只监听目标内网 IP（`--ip` 指定的地址，缺省自动探测内网 IP，失败回退 `127.0.0.1`）的 `53/udp`，可用 `--host`、`--dns-port` 覆盖；只有需要所有网卡时才显式 `--host 0.0.0.0`。测试设备的 Wi-Fi DNS 指向实验机内网 IP。
- 只处理单问题（QDCOUNT=1）、opcode=0 的标准查询；畸形报文、非查询报文会被丢弃，不返回错误响应。
- 域名匹配规则：将查询名转小写、去掉末尾的点，对 `LAB_DOMAINS` 中的每一项 `h` 判断 `q == h or q.endswith("." + h)`，因此列表中的域名同时覆盖其子域。
- 命中时：
  - `A`（type=1、class=1）返回一条 A 记录，值为 `--ip`，TTL 60；
  - 其他类型（如 `AAAA`、`TXT`、`HTTPS`/type 65）返回 `NOERROR` 空答案。
- 未命中时：在工作线程中把原始查询报文转发给 `--upstream`（默认值见 `lan/site_config.py`，格式 `HOST:PORT`，上游主机名启动时解析一次），等待响应并回送；超时或失败时返回 `SERVFAIL`。
- 转发并发上限为 32；达到上限或线程创建失败时返回 `SERVFAIL`。每个转发查询最长等待 2 秒；命中查询在主循环内直接应答，不会被慢上游阻塞。上游回复必须匹配事务 ID、QR 位与问题区（域名、类型、类）后才会被采用。
- 它服务于本地实验，不是高性能或完整的递归解析器；不做缓存、EDNS 协商与 DNSSEC 校验。
- 日志只记录查询名、类型与结果（命中/空答案/转发/SERVFAIL），不记录页面数据。

默认实验域名（`site_config.LAB_DOMAINS`）：

```text
verify.example.test
portal.example.test
accounts.example.test
www.example.test
student.example.test
example.test
```

它们全部位于保留的 `.test` 命名空间；`example.test` 同时覆盖其他子域。站点证书的 SAN 与匹配列表保持同一份配置来源。

## L2：HTTPS 与自签证书链

代码位置：`lan/webview_lan.py` 的服务启动部分、`tools/make_certs.py`、`tools/make_profile.py`。

- 实验机启动两个 HTTP 服务实例（默认 HTTP 80、HTTPS 443），共用同一个请求处理器与同一份页面字节。
- HTTPS 使用 `ssl.SSLContext(PROTOCOL_TLS_SERVER)`，最低 TLS 1.2，加载 `lan/certs/web.crt` 与 `lan/certs/web.key`。
- 服务端只发送叶证书；发起连接的设备通过系统信任的根证书（`WebView Trust Lab CA`）并校验叶证书的主机名、有效期与用途来完成信任判断。
- CA 与叶证书由 `tools/make_certs.py` 生成：
  - 根 CA：RSA 3072、SHA-256、`BasicConstraints(ca=True, path_length=0)`、`keyCertSign`/`crlSign`，默认 3650 天，CN 为 `WebView Trust Lab CA`；
  - 服务器证书：RSA 2048、SHA-256、CN 为 `verify.example.test`，`BasicConstraints(ca=False)`、`digitalSignature`/`keyEncipherment`、EKU `serverAuth`，有效期最多 397 天，SAN 覆盖 `LAB_DOMAINS` 全部域名；
  - 默认 `notBefore` 比生成时间早 1 小时，以减少设备与实验机时钟偏差带来的问题。
- 复用与续签：
  - 已有 CA 通过证书解析、CA 标志、有效期与私钥匹配检查时复用；
  - 已有服务器证书通过签名、密钥、有效期、SAN 覆盖与剩余有效期（不足 30 天则重签）检查时跳过；
  - `--force-leaf` 只重签服务器证书（CA 不变）；`--force` 重建 CA 并重签服务器证书。
- 私钥为 PEM（PKCS#8）文件，写入后尽力设为仅当前用户可读；它们是本地实验凭证，不入版本库，也不应复用于任何其他环境。
- Apple 描述文件由 `tools/make_profile.py` 生成：
  - 只包含根证书 DER（`PayloadType=com.apple.security.root`），不含任何私钥；
  - UUID 由 CA DER 的 SHA-256 摘要派生，同一 CA 重复生成得到相同内容，已是最新时不重写；
  - 不设置不可移除（`PayloadRemovalDisallowed=False`），测试后可正常删除。

证书与描述文件的完整参数、校验命令和轮换步骤见 [certificates.md](certificates.md)。

## L3：WebView 信任边界

WebView 不会因为页面“看起来像”学生认证页就信任它。一次 HTTPS 导航至少要经过：

1. 系统解析域名（本实验由本地 DNS 返回实验机 IP）；
2. TLS 握手，服务端出示叶证书；
3. 系统网络栈/WebView 校验证书链、主机名、有效期与 EKU，并检查根证书是否被系统信任；
4. 建立连接后，WebView 才加载 HTML、脚本与本地数据。

因此实验设备上必须同时完成三件事：安装并完全信任根证书、把 Wi-Fi DNS 指向实验机、关闭会绕开本地 DNS 或 HTTPS 的代理类设置。任何一环缺失，都可能表现为证书警告、DNS 解析失败或仍然访问到外部地址。

本仓库不包含任何真实平台的页面、接口或账号逻辑。演示页由 `data.json` 与 `lan/index.template.html` 在本地构建，仅用于观察渲染与信任边界；页面里的二维码为版式示意，不可扫描解析。

## 页面构建与编辑 token

入口：`python tools/build_page.py`（`tools/setup.py` 会以默认路径调用它）。

数据校验与合并：

- `data.json` 顶层必须是 JSON 对象，允许 UTF-8 BOM；
- 所有字段值必须是字符串；未知字段会被忽略并给出提示；
- 缺少的字段用 `tools/build_page.py` 中的 `DEFAULTS` 补齐；完整字段列表与默认值以 `DEFAULTS` 和 `data.example.json` 为准。

安全注入：

- 模板必须同时包含 `__DATA_JSON__` 与 `__EDIT_TOKEN__`；
- 先替换 token，再替换数据，避免数据里的占位符文本被误替换；
- JSON 使用 `ensure_ascii=False` 保留中文，并转义 `&`、`<`、`>`、U+2028、U+2029，防止提前闭合 `<script>` 或破坏 JavaScript 字符串；
- 构建结果若仍残留任一占位符则中止并报错；
- 输出先写入同目录的 `.tmp` 文件，再用 `os.replace` 原子替换。

编辑 token：

- 优先级：`--token`（8~128 位十六进制）> token 文件内容 > 新生成（`secrets.token_hex(8)`，16 位十六进制）；
- 新生成的 token 写入 `lan/.edit_token`（尽力设为 0600）；
- 构建输出只打印各关键字段的“已填/未填”状态与编辑 URL，不打印字段值；
- 编辑 token 只控制演示页编辑面板是否显示（`?k=`），不是访问控制：生成页面源码里可以直接看到 token。

模板取数据与 token 的方式（字段名以模板实际内容为准）：

```js
window.__PRELOAD__ = __DATA_JSON__;
var TOKEN = "__EDIT_TOKEN__";
```

## HTTP 服务

代码位置：`lan/webview_lan.py` 的 `make_handler`。

- HTTP 与 HTTPS 提供同一组路由，默认 `GET` / `HEAD` / `POST`；路由只看 `urlsplit(self.path).path`，忽略查询串。
- 页面路径（`/` 及其他不在白名单中的路径）要求 `Host` 头的主机部分（忽略大小写、端口与末尾的点）属于 `LAB_DOMAINS` 或其子域；直接使用 IP 或伪造 Host 时返回 `421`。`/ca.crt`、`/ca.mobileconfig`、`/healthz`、`/favicon.ico` 不受此限制，手机可以继续按 IP 下载描述文件。
- `POST` 会先读取并丢弃请求体（最多 8 MiB，超过则关闭连接），随后按普通路由处理。
- 响应统一带 `Content-Length` 与 `Cache-Control: no-store`；`HEAD` 不发送响应体。
- 端点：

| 路径 | 行为 |
| --- | --- |
| `/ca.crt` | 返回 `ca.crt`；缺失时 `404` |
| `/ca.mobileconfig` | 返回 Apple 描述文件；缺失时 `404` |
| `/healthz` | `200`，正文 `ok` |
| `/favicon.ico` | `204 No Content` |
| 其他路径（含 `/`） | `Host` 属于 `LAB_DOMAINS`（含子域）时 `200`，返回当前页面文件（默认 `lan/index.html`）；否则 `421` |

- 启动时若缺少页面、`web.crt` 或 `web.key`，服务会打印缺失清单并退出，提示先运行 `python tools/setup.py`；缺少 `ca.crt` 或描述文件时仅对应端点返回 404。
- 访问日志只打印方法与路径，不打印查询串；TLS 或连接异常只打印一行类型信息，不输出 traceback。

## 启动与退出

- 启动顺序：读取页面与证书/描述文件 → 构建 SSL 上下文 → 绑定 DNS UDP 端口 → 绑定 HTTP → 绑定 HTTPS。任一步绑定失败都会关闭已打开的资源并以非零码退出。
- 绑定失败会区分“端口被占用或权限不足”，并提示常见占用者（其他 DNS/代理软件、Windows ICS）。程序不会自动结束占用端口的进程，也不会修改防火墙。
- 启动成功后打印内网 IP、监听地址、页面地址（`https://verify.example.test/`，并提示直接 IP 访问页面会返回 `421`）、`/ca.crt`、`/ca.mobileconfig`、`/healthz`、编辑入口（若存在 token）以及 `nslookup`/`curl` 自测命令。
- 按 Ctrl+C 后停止 DNS 循环、关闭两个 HTTP 服务并回收线程。

## 自动化测试边界

`python tests/run_all.py` 在临时目录与随机高端口上运行，不访问公网、不修改仓库生成物：

- DNS：命中域名的 A 记录、AAAA 空答案、未命中转发、慢上游不阻塞命中查询；
- HTTP/HTTPS：端点状态码、内容类型、页面与描述文件下载、`GET`/`HEAD`/`POST`；页面 `Host` 校验（IP 或伪造 Host → `421`）、按 IP 下载 `/ca.crt`（`200`）；
- 证书：SAN 覆盖 `LAB_DOMAINS`、有效期上限、EKU、签发关系、密钥匹配；
- 描述文件：仅含根证书，载荷类型与 DER 内容匹配；
- 页面构建：占位符替换与残留检查、数据注入与 `<`/`>`/`&` 转义、token 生成/注入与编辑 URL 输出；
- 仓库卫生：必需文件、`.gitignore` 覆盖、无真实私钥或证件号模式、示例数据为演示值、无目标标识残留、无未替换占位符。

不在自动化范围：DNS 上游失败/`SERVFAIL`、转发并发上限与上游回复校验路径；真实设备上的描述文件安装、完全信任开关、Wi-Fi DNS 生效、第三方 App 的 WebView 端到端行为。这些必须在授权的测试环境中自行验证。

## 安全边界

- 这是实验工具，不是面向不可信网络的加固服务：默认只绑定目标内网 IP，显式 `--host 0.0.0.0` 时会监听所有网卡；无身份认证，页面虽有 `Host` 白名单校验，但 CA/描述文件/健康检查仍可按 IP 访问，同网段设备都能下载。
- 编辑 token 不是口令，不能防止他人查看或修改生成页面；不要把真实个人数据写入 `data.json`。
- 安装并信任实验 CA 会扩大设备的信任范围；测试后应删除描述文件、关闭完全信任并恢复 DNS。
- 生成的 CA 私钥、服务器私钥、`data.json` 与 `lan/index.html` 都属于本地敏感运行产物，已被 `.gitignore` 排除，不要提交或分享。
- 仅用于授权的安全研究、教学与测试环境；请勿向未授权设备安装证书，也不要用于伪造学生身份或规避第三方身份核验。
