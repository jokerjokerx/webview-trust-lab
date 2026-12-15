# 证书与描述文件

本实验室使用一个本地自签 CA 与一张服务器证书，把信任链约束在实验机与测试设备之间。所有证书都在本机生成，默认写入 `lan/certs/`，该目录已被 `.gitignore` 排除。

## 产物

| 文件 | 内容 | 是否入库 |
| --- | --- | --- |
| `lan/certs/ca.crt` | 本地 CA 证书（PEM） | 否 |
| `lan/certs/ca.key` | 本地 CA 私钥（PKCS#8 PEM，尽力设为 0600） | 否 |
| `lan/certs/web.crt` | 服务器证书（PEM） | 否 |
| `lan/certs/web.key` | 服务器私钥（PKCS#8 PEM，尽力设为 0600） | 否 |
| `lan/certs/ca.mobileconfig` | Apple 描述文件，仅含 CA 根证书 | 否 |
| `lan/certs/.gitkeep` | 保留空目录 | 是 |

## 根 CA 参数

| 项 | 值 |
| --- | --- |
| 主体 CN | `WebView Trust Lab CA`（可用 `--ca-name` 覆盖） |
| 密钥 | RSA 3072 |
| 签名 | SHA-256 |
| 有效期 | 3650 天 |
| 基本约束 | `CA:TRUE`，`pathlen:0` |
| 密钥用途 | `keyCertSign`、`crlSign`（critical） |
| 扩展 | SubjectKeyIdentifier / AuthorityKeyIdentifier |

## 服务器证书参数

| 项 | 值 |
| --- | --- |
| 主体 CN | `verify.example.test` |
| 密钥 | RSA 2048 |
| 签名 | 由本地 CA 用 SHA-256 签发 |
| 有效期 | 默认 397 天，`--days` 可调低，超过上限会被限制 |
| 生效时间 | 生成时间提前 1 小时 |
| SAN | `verify.example.test`、`portal.example.test`、`accounts.example.test`、`www.example.test`、`student.example.test`、`example.test` |
| 基本约束 | `CA:FALSE` |
| 密钥用途 | `digitalSignature`、`keyEncipherment` |
| EKU | `serverAuth` |
| 扩展 | SubjectKeyIdentifier / AuthorityKeyIdentifier |

`LAB_DOMAINS` 与 SAN 列表共用 `lan/site_config.py` 这一份配置来源；修改域名列表后应重新运行证书工具与页面构建。

## Apple 描述文件

- 由 `tools/make_profile.py` 从 `ca.crt` 生成，只包含根证书的 DER 数据，**不含任何私钥**；
- 载荷类型为 `com.apple.security.root`；
- 描述文件与证书载荷的 UUID 由 CA 证书摘要派生：同一个 CA 重复生成会得到相同内容，已是最新时不重写文件；
- 不设置不可移除（`PayloadRemovalDisallowed=False`），测试后可以正常删除。

## 生成与轮换

```bat
:: 生成或复用 CA，并按需生成/续签服务器证书
python tools/make_certs.py

:: 只强制重签服务器证书（CA 不变，设备无需重装描述文件）
python tools/make_certs.py --force-leaf

:: 重建 CA 并重签服务器证书（设备必须重新安装描述文件并信任）
python tools/make_certs.py --force

:: 调低服务器证书有效期
python tools/make_certs.py --days 300

:: 由当前 CA 生成描述文件
python tools/make_profile.py
```

`python tools/setup.py` 会按默认路径调用上述工具；`--renew-leaf` 与 `--force-certs` 分别透传为服务器证书重签与 CA 重建。

### 复用与续签规则

- **CA**：`ca.crt` 与 `ca.key` 存在、证书可解析、带 CA 标志、在有效期内、私钥与证书匹配时复用；否则重建。
- **服务器证书**：`web.crt` 与 `web.key` 存在、密钥匹配、由当前 CA 签发、在有效期内、SAN 覆盖全部 `LAB_DOMAINS`、且剩余有效期超过 30 天时复用；否则重签。
- `--force-leaf` 强制重签服务器证书；`--force` 强制重建 CA 与服务器证书。
- 服务器证书默认 397 天；`--days` 超过该上限时会被限制到上限。

### 查看证书（可选）

需要本机有 OpenSSL（Windows 可用 Git Bash 自带的 `openssl`）：

```bash
openssl x509 -in lan/certs/ca.crt -noout -text
openssl x509 -in lan/certs/web.crt -noout -text
openssl verify -CAfile lan/certs/ca.crt lan/certs/web.crt
```

`openssl verify` 只验证签名链，不验证主机名；自动化测试会检查 SAN、EKU、有效期、签发关系与私钥匹配。

## 在测试设备上安装（iOS）

1. 设备与实验机连接同一 Wi-Fi；
2. Safari 打开 `http://<实验机IP>/ca.mobileconfig`（示例：`http://192.168.1.50/ca.mobileconfig`）；
3. 允许下载后，进入 设置 → 通用 → VPN 与设备管理（或「已下载描述文件」）→ 安装，输入锁屏密码；
4. 进入 设置 → 通用 → 关于本机 → 证书信任设置，为 `WebView Trust Lab CA` 打开「完全信任」；
5. 此时再访问 `https://verify.example.test/` 不应再出现证书警告。

描述文件必须通过 HTTP 下载：设备在信任 CA 前无法验证本地的 HTTPS 证书。也可以在电脑上下载 `http://<实验机IP>/ca.crt` 后通过 AirDrop/文件传入设备，但 iOS 推荐使用描述文件方式。

## 移除

- 设置 → 通用 → VPN 与设备管理 → 选择描述文件 → 移除描述文件；与其关联的根证书与信任设置会一并移除。
- 如果设备上通过其他方式手动安装了 `ca.crt`，需在 设置 → 通用 → 关于本机 → 证书信任设置 中关闭并删除。

## 常见问题

| 现象 | 可能原因 | 处理 |
| --- | --- | --- |
| Safari 仍提示证书不受信任 | 未安装描述文件，或未打开完全信任 | 按上文第 3、4 步重做 |
| 证书警告提示名称不匹配 | 访问的域名不在 SAN 中，或访问了 `--ip` 之外的地址 | 只访问 `LAB_DOMAINS` 中的域名，或同步修改 `lan/site_config.py` 后重新生成证书 |
| 提示证书已过期/尚未生效 | 证书过期，或设备与实验机时间相差过大 | 运行 `python tools/make_certs.py --force-leaf`；校准两侧时间 |
| 描述文件无法安装 | 使用了 HTTPS 下载，或下载未完成 | 改用 `http://<实验机IP>/ca.mobileconfig` 重新下载 |
| 重建 CA 后设备又报错 | 设备仍信任旧 CA，未安装新描述文件 | 删除旧描述文件，重新下载并安装，再打开完全信任 |

## 安全提示

- 私钥只用于本地实验，不入版本库，也不要复用到任何其他环境；每个实验环境都应生成自己的 CA。
- 安装并信任 `WebView Trust Lab CA` 后，设备会信任由该 CA 签发的任意证书，这是实验本身需要的信任范围；测试结束后请删除描述文件并恢复 DNS。
- 不要向未授权设备安装证书，也不要在生产网络中长期保留该信任设置。
