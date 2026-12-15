# 快速开始

在 Windows 上把「学生认证 WebView 信任链实验室」跑起来，并用一台与实验机处于同一 Wi-Fi 的测试设备验证本地 DNS、自签 CA 与 WebView 的信任链。全程只涉及本地网络，不访问任何真实平台。

## 准备

- 实验机：Windows 10/11；Python ≥ 3.10。
- 测试设备：与实验机处于同一 Wi-Fi/网段（示例为 iOS；其他系统手动配置证书与 DNS）。
- 管理员权限：服务默认绑定目标内网 IP 的 53/udp、80/tcp、443/tcp。
- 关闭测试设备上的 VPN、HTTP 代理与 iCloud 专用代理。

## 1. 安装依赖

```bat
python -m pip install -r requirements.txt
```

服务本身只使用 Python 标准库；`cryptography` 仅用于证书与 Apple 描述文件工具，以及测试中的证书断言。

## 2. 生成配置、证书、描述文件与页面

```bat
python tools/setup.py
```

首次运行会：

1. 检查 Python、`cryptography` 与必需文件；
2. 从 `data.example.json` 复制出 `data.json`；
3. 生成（或复用）本地 CA 与服务器证书到 `lan/certs/`；
4. 由 CA 生成 `lan/certs/ca.mobileconfig`；
5. 把 `data.json` 安全注入 `lan/index.template.html`，生成 `lan/index.html`。

编辑 `data.json` 后重新运行 `python tools/setup.py`，或只重建页面：

```bat
python tools/build_page.py
```

### `data.json` 字段

字段列表与默认值以 `data.example.json` 和 `tools/build_page.py` 中的 `DEFAULTS` 为准。示例数据是明确的虚构值（如 `示例姓名`、`S-2026-0001`、`Example University`），请不要填入真实个人信息。

| 类别 | 字段 | 说明 |
| --- | --- | --- |
| 基本资料 | `name`（姓名）、`sex`（性别）、`school`（学校）、`level`（层次）、`form`（学习形式）、`major`（专业） | 演示页头部与字段列表使用 |
| 学生信息 | `nation`（国籍）、`years`（学制）、`cat`（项目类别）、`branch`（分院）、`dept`（系所）、`class`（班级）、`sid`（学生编号）、`enroll`（入学日期）、`grad`（毕业时间）、`status`（在读状态）、`leave`（离校日期） | 空的分院、班级、离校日期行不显示 |
| 报告与照片 | `code`（报告编号）、`photo1`、`photo2`（`data:image/` 内嵌照片） | 报告页使用 `code`、`nation`、`years`、`cat`、`sid`、`enroll`、`status`；照片只接受内嵌 data URI |

- 所有字段值必须是字符串；未知字段会被忽略并给出提示；
- 缺少的字段会用 `DEFAULTS` 补齐；
- 字段值会做 HTML/JavaScript 安全转义，不会被执行。

### 编辑 token

首次构建会生成 `lan/.edit_token`（16 位十六进制），并打印带 `?k=` 的编辑 URL。打开该 URL 可显示演示页的编辑面板。编辑 token 只控制面板显隐，不是访问控制——生成的页面源码中可以看到它。

```bat
python tools/build_page.py --token 0123456789abcdef
```

token 必须是 8~128 位十六进制。也可以修改 `lan/.edit_token` 后重新构建。

## 3. 启动服务

```bat
lan\start.bat
```

`start.bat` 会按需自提权（Windows UAC），提权后每次启动都会先运行 `tools/setup.py`（检查配置、证书与页面，证书临近到期会自动续签），再启动服务。也可以手动先运行 `python tools/setup.py`，再运行：

```bat
python lan/webview_lan.py
```

需要管理员权限；启动参数：

```bat
python lan/webview_lan.py --ip 192.168.1.50
```

- `--ip`：DNS 命中记录返回的地址，默认自动探测内网 IP，失败时回退 `127.0.0.1`；做设备测试时应显式指定实验机的局域网 IP。
- `--host`：监听地址，默认取 `--ip` 指定的或自动探测到的目标内网 IP；只有需要监听所有网卡时才显式设为 `0.0.0.0`。
- `--dns-port` / `--http-port` / `--https-port`：默认 `53` / `80` / `443`。
- `--page` / `--cert-dir` / `--upstream`：页面路径、证书目录与上游 DNS（默认值见 `lan/site_config.py`）；`--upstream` 格式 `HOST:PORT`。
- 全部参数：`python lan/webview_lan.py --help`。

启动成功后终端会打印实验机 IP、监听地址、页面地址（`https://verify.example.test/`）、描述文件下载地址、健康检查地址、编辑入口，以及自测命令。以下均以示例 IP `192.168.1.50` 代替，实际以启动输出为准。

## 4. 测试设备（iOS）

1. 连接与实验机相同的 Wi-Fi。
2. Safari 打开 `http://192.168.1.50/ca.mobileconfig`，允许下载描述文件。
3. 设置 → 通用 → VPN 与设备管理（或「已下载描述文件」）→ 安装描述文件，输入锁屏密码。
4. 设置 → 通用 → 关于本机 → 证书信任设置 → 为 `WebView Trust Lab CA` 打开完全信任。
5. 设置 → 无线局域网 → 当前网络 → 配置 DNS → 手动：删除其他 DNS，只添加 `192.168.1.50` 并存储。
6. 关闭 VPN、HTTP 代理与 iCloud 专用代理。
7. Safari 打开 `https://verify.example.test/`，应显示示例数据里的 Example University 学生认证演示页。
8. 打开 `https://verify.example.test/healthz`，应返回 `ok`。

> 描述文件下载地址必须是未加密的 HTTP（`http://192.168.1.50/ca.mobileconfig`）。设备在信任 CA 之前无法通过 HTTPS 验证本地证书，所以证书与描述文件通过 HTTP 分发。
>
> 页面只接受实验域名的 `Host`：直接按 IP 打开 `/` 会返回 `421`。`/ca.crt`、`/ca.mobileconfig`、`/healthz` 与 `/favicon.ico` 不受此限制，仍可按 IP 访问。

其他系统（Android、桌面）：可把 `lan/certs/ca.crt` 手动导入系统受信任的根证书，并把 DNS 指向实验机。具体步骤因系统版本而异，本仓库只提供证书文件，不提供自动化脚本。

## 5. 观察点

- **DNS**：设备访问 `verify.example.test` 时，实验机终端会打印查询日志（命中/空答案/转发/SERVFAIL）。
- **CA 证书**：`http://192.168.1.50/ca.crt` 可直接下载本地 CA 证书；描述文件地址为 `http://192.168.1.50/ca.mobileconfig`。
- **HTTPS**：`https://verify.example.test/ca.crt` 与 `/ca.mobileconfig` 同样可下载，但设备首次仍需通过 HTTP 取描述文件。
- **页面**：演示页只使用本地构建的 `data.json`，不发起任何真实平台请求。

## 6. 本机回环自测（不需要测试设备）

```bat
python lan/webview_lan.py --ip 127.0.0.1 --host 127.0.0.1 --dns-port 5353 --http-port 8080 --https-port 8443
```

另开一个终端：

```bat
nslookup -port=5353 verify.example.test 127.0.0.1
curl -s http://127.0.0.1:8080/healthz
curl -s --cacert lan/certs/ca.crt --resolve verify.example.test:8443:127.0.0.1 https://verify.example.test:8443/healthz
```

Linux/macOS 上把 `nslookup` 换成 `dig @127.0.0.1 -p 5353 verify.example.test` 即可。

## 7. 停止与恢复

- 在实验机终端按 `Ctrl+C` 停止服务（会关闭 DNS 与 HTTP/HTTPS 监听）。
- 在测试设备上：删除描述文件 → 关闭完全信任 → 把 Wi-Fi DNS 改回自动 → 关闭手动添加的 DNS。
- 如需清理本地生成物：删除 `data.json`、`lan/index.html`、`lan/.edit_token` 与 `lan/certs/` 下的文件（保留 `.gitkeep`），重新运行 `python tools/setup.py` 即可再生成。

## 8. 下一步

- 三层信任模型与代码结构：[architecture.md](architecture.md)
- 证书与描述文件参数：[certificates.md](certificates.md)
- 端口、DNS、证书与描述文件问题：[troubleshooting.md](troubleshooting.md)
- 设计取舍与实验观察：[design-notes.md](design-notes.md)
