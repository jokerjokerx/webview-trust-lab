# 故障排查

按「现象 → 原因 → 检查 → 处理」排查。先在实验机运行 `python tests/run_all.py`，确认本地环境本身正常。

## 端口与权限

| 现象 | 原因 | 检查 | 处理 |
| --- | --- | --- | --- |
| 启动提示 53 端口无法绑定 | 其他 DNS/代理软件占用 53/udp，或没有管理员权限 | `netstat -ano | findstr :53`；任务管理器查看占用进程 | 结束或停止占用 53 的软件（如 Clash/mihomo、其他 DNS 服务），或用管理员终端运行；仅回环自测时可改用 `--dns-port 5353` |
| 53 被 Windows ICS（SharedAccess）占用 | 启用了 Internet 连接共享 | `Get-Service SharedAccess` | 不需要共享时停止该服务；需要共享时无法让本服务绑定 53，改用其他 DNS 端口并仅做本机测试 |
| 80/443 无法绑定 | IIS、代理软件或其他 Web 服务占用，或权限不足 | `netstat -ano | findstr :80`、`:443` | 停止占用者，或用 `--http-port` / `--https-port` 换端口（设备测试仍推荐 80/443） |
| 启动时提示缺少页面或证书 | 尚未初始化 | 查看错误中的缺失文件清单 | 运行 `python tools/setup.py`，再启动 |
| 启动成功但测试设备连不上服务 | 服务默认只绑定 `--ip` 指定的或自动探测到的目标内网 IP | 看启动输出中的“监听”与 IP；在设备上访问 `http://<实验机IP>/healthz` | 用 `--ip <实验机内网IP>` 显式指定可达地址；确需监听所有网卡时显式加 `--host 0.0.0.0`；检查 Windows 防火墙是否放行对应端口 |

程序只报告绑定失败，不会自动结束其他进程，也不会修改防火墙。
服务默认绑定目标内网 IP；只有显式 `--host 0.0.0.0` 才监听所有网卡。

## DNS

| 现象 | 原因 | 检查 | 处理 |
| --- | --- | --- | --- |
| 设备仍打开外部地址 | 设备 Wi-Fi DNS 未指向实验机，或有多条 DNS | 设置 → 无线局域网 → 当前网络 → 配置 DNS | 改为手动，只填实验机内网 IP |
| DNS 设置不生效 | 设备开启了 VPN、iCloud 专用代理、加密 DNS（DoH）或代理 App | 查看 VPN/代理/专用代理开关 | 全部关闭后重试 |
| 设备与实验机不在同一网段 | 访客 Wi-Fi、AP 隔离、多 VLAN | 在设备浏览器访问 `http://<实验机IP>/healthz` | 连接到同一 Wi-Fi；检查路由器是否开启了设备间隔离（AP 隔离） |
| 本地域名返回错误地址 | 启动时 `--ip` 不是设备可达的地址 | 看启动输出中的 IP | 显式指定 `--ip <实验机内网IP>` 后重启 |
| 其他域名无法解析 | 上游 DNS 不可达，返回 SERVFAIL | 查看终端 DNS 日志中的 SERVFAIL | 用 `--upstream 8.8.8.8:53` 或 `--upstream 114.114.114.114:53` 指定可用上游 |
| 只有 IPv6 或无 IPv4 网络 | 服务只返回 IPv4 A 记录，AAAA 返回空答案 | 查看网络配置 | 使用 IPv4 网络；本实验不支持 IPv6 地址 |
| `nslookup` 命中但浏览器不生效 | 浏览器使用了安全 DNS 或设备缓存 | 用 `https://verify.example.test/healthz` 直接测试 | 关闭浏览器安全 DNS；重启 Wi-Fi 或重启浏览器刷新缓存 |

本机检查：

```bat
nslookup -port=53 verify.example.test 192.168.1.50
```

日志中会出现 `[dns] verify.example.test type=A -> 192.168.1.50` 之类的行；未命中会显示转发或 SERVFAIL。

## 证书与 HTTPS

| 现象 | 原因 | 检查 | 处理 |
| --- | --- | --- | --- |
| 提示「此连接非私人连接」或证书不受信任 | 未安装描述文件，或未打开完全信任 | 设置 → 通用 → 关于本机 → 证书信任设置 | 安装 `http://<实验机IP>/ca.mobileconfig`，再为 `WebView Trust Lab CA` 打开完全信任 |
| 打开页面返回 `421` | `Host` 不在 `LAB_DOMAINS` 中（按 IP 访问，或用了伪造的域名） | 地址栏是否为 `https://verify.example.test/` | 改用实验域名访问页面；`/ca.crt`、`/ca.mobileconfig`、`/healthz` 与 `/favicon.ico` 仍可按 IP 访问 |
| 提示主机名不匹配 | 访问地址不在证书 SAN 中 | 查看 `lan/site_config.py` 的 `LAB_DOMAINS` | 只访问列表中的域名；或修改列表后重新生成证书与页面 |
| 提示证书已过期/尚未生效 | 证书过期，或设备与实验机时间不一致 | 看实验机系统时间；查看 `lan/certs/web.crt` 的日期 | 校准时间；运行 `python tools/make_certs.py --force-leaf` 并重启服务 |
| 重建 CA 后出现证书警告 | 设备仍信任旧 CA | 设备上的描述文件是否为新下载的 | 删除旧描述文件，重新安装新描述文件并打开完全信任 |
| 描述文件无法安装/显示未验证 | 使用了 HTTPS 地址，或从非 Safari 下载 | 下载地址是否为 `http://<实验机IP>/ca.mobileconfig` | 用 Safari 打开 HTTP 地址重新下载；自签描述文件显示「未验证」属正常 |
| `https://verify.example.test/` 打不开但 HTTP 正常 | HTTPS 证书未加载，或 443 未监听 | 查看启动日志；`curl` 本机测试 | 确认 `lan/certs/web.crt`、`web.key` 存在；重新运行 setup；重启服务 |
| 证书警告只在某个 App 中出现 | 该 App 可能使用固定的校验策略或自带信任库 | 用 Safari 访问同一地址对比 | 这类行为不在本仓库测试范围；不要通过修改仓库来尝试规避 |

本机 HTTPS 检查：

```bat
curl -s --cacert lan/certs/ca.crt --resolve verify.example.test:8443:127.0.0.1 https://verify.example.test:8443/healthz
```

（先按快速开始中的回环参数启动服务。）

## 页面与数据

| 现象 | 原因 | 检查 | 处理 |
| --- | --- | --- | --- |
| 页面 404 或空白 | 尚未生成 `lan/index.html` | 查看 `lan\` 目录 | 运行 `python tools/setup.py` 或 `python tools/build_page.py` |
| 页面显示的是旧数据 | 修改 `data.json` 后未重新构建 | 文件修改时间 | 重新运行 `python tools/build_page.py`，刷新页面 |
| 构建报 JSON 错误 | `data.json` 语法错误或不是对象 | 看错误行/列 | 修正 JSON；所有字段值必须是字符串 |
| 编辑面板不出现 | 未带正确 `?k=`，或 token 已变 | 查看构建输出与 `lan/.edit_token` | 用新 token 重新构建并打开编辑 URL |
| 编辑面板显示但改了不生效 | 编辑面板只在页面本地生效 | — | 修改 `data.json` 后重新运行 `python tools/build_page.py` |
| 页面里有些字段为空 | 对应字段在 `data.json` 中为空字符串 | 查看 `data.json` 与 setup/build 输出中的空字段提示与已填/未填状态 | 填写字段后重新构建；空值不会被自动填充 |

## `tools/setup.py` 与测试

| 现象 | 原因 | 处理 |
| --- | --- | --- |
| `No module named 'cryptography'` | 未安装依赖 | `python -m pip install -r requirements.txt` |
| Python 版本过低 | 需要 Python ≥ 3.10 | 升级 Python |
| 测试失败 | 代码或环境异常 | 看测试输出中的模块与断言；先确认 `python` 为本项目使用的解释器 |
| 端口相关的测试失败 | 测试应使用随机高端口；若失败多为环境/防火墙拦截 | 关闭安全软件对本机回环随机端口的拦截后重试 |

## 第三方 App 与系统差异

以下情况**不在**本仓库的测试与保证范围内：

- 第三方 App 使用自带网络栈、证书固定（pinning）或拒绝用户安装的根证书；
- 系统版本、WebView 内核或浏览器策略不同导致的行为差异；
- App 内部使用 DoH、代理或其他解析方式绕开本地 DNS；
- App 对页面内容或数据有额外校验。

本仓库只验证本地 DNS、HTTPS 与自签 CA 这条链路本身。若 Safari 能打开而某个 App 不能，应先确认差异来自 App 还是本地配置，不要把 App 的行为当作本项目的测试结果。

## 仍无法解决

整理以下信息提交 Issue（先脱敏，勿含真实个人信息、证书/私钥、token、完整内网地址）：

1. 系统与 Python 版本、是否管理员运行；
2. 执行的命令与完整报错行；
3. 已经尝试过的排查项；
4. 是否涉及 iOS 描述文件/完全信任/DNS 手动配置；
5. `python tests/run_all.py` 的结果。
