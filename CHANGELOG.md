# 更新日志

本文件记录「WebView Trust Lab：本地信任链教学与 QA」的显著变更。格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，版本号遵循 [语义化版本](https://semver.org/lang/zh-CN/)。

## [Unreleased]

- 更新仓库首页与阅读入口：用虚构示例开展课堂教学，仅在自有或已获授权的环境中做本地 QA；项目不用于诊断第三方服务。保留无需改设备的课堂入口。（[#3](https://github.com/jokerjokerx/webview-trust-lab/pull/3)、[#4](https://github.com/jokerjokerx/webview-trust-lab/pull/4)）

### 静态课堂资料包 0.1.1 · 2026-12-21

- [六文件离线资料包](https://github.com/jokerjokerx/webview-trust-lab/archive/5e38b2ee0f21518e52bdc9772a9bead082452a4d.zip)：新增可直接双击的学生题面和教师评分页，保留原版 Markdown 与 MIT 许可证。此编号仅针对课堂资料，不代表服务程序版本发生变化。

## [0.1.0] - 2026-12-15

首个公开实验版本。

### Added

- 本地 DNS 分流服务：命中实验域名的 A 查询返回实验机地址，AAAA 等类型返回空答案，未命中由工作线程转发上游 DNS（并发上限 32，校验事务 ID、QR 位与问题区），上游失败返回 SERVFAIL；慢上游不阻塞命中查询。
- 本地 HTTP/HTTPS 服务：`/` 页面、`/ca.crt`、`/ca.mobileconfig`、`/healthz`、`/favicon.ico`；页面只对实验域名的 `Host` 提供，按 IP 或伪造 Host 访问 `/` 返回 `421`，证书、描述文件与健康检查仍可按 IP 访问。
- `tools/setup.py`：检查环境、初始化 `data.json`、串联证书/描述文件/页面构建。
- `tools/make_certs.py`：本地 CA 与服务器证书的生成、复用、续签。
- `tools/make_profile.py`：由 CA 生成幂等的 Apple 描述文件。
- `tools/build_page.py`：校验 `data.json`、安全注入模板、管理编辑 token。
- `lan/start.bat`：Windows 初始化与自提权启动；提权后每次启动都会先运行 `tools\setup.py`（检查配置、证书并按需续签）。
- 自动化测试（19 项）：DNS、HTTP/HTTPS、页面 `Host` 校验、证书链、描述文件、页面构建、仓库卫生与命名扫描。
- 文档：快速开始、架构、证书与描述文件、故障排查、设计取舍。
- `.github` 的 Issue/PR 模板与 CI 工作流。

### Changed

- 公开版本统一命名为「学生认证 WebView 信任链实验室」（WebView Trust Lab）。
- 服务文件为 `lan/webview_lan.py`，配置为 `lan/site_config.py`，页面模板为 `lan/index.template.html`，示例数据为 `data.example.json`。
- 根 CA 名称统一为 `WebView Trust Lab CA`，服务器证书 CN 为 `verify.example.test`，SAN 覆盖 `LAB_DOMAINS` 全部 6 个域名（`verify.example.test`、`portal.example.test`、`accounts.example.test`、`www.example.test`、`student.example.test`、`example.test`）。
- 描述文件文件名与端点统一为 `ca.mobileconfig`。
- 演示数据改为通用示例字段（`示例姓名`、`S-2026-0001`、`Example University`），不包含真实个人信息。
- 服务默认只绑定目标内网 IP，显式 `--host 0.0.0.0` 才监听所有网卡。
- HTTP/HTTPS 对实验域名的未保留路径返回本地页面；`Host` 不在 `LAB_DOMAINS` 中时返回 `421`。

### Removed

- 移除了 `docs/assets/` 下的旧版页面与终端截图。
- 移除了旧命名、旧端点与个人数据字段的引用。

### Security

- `.gitignore` 忽略 `data.json`、`lan/index.html`、`lan/.edit_token` 与 `lan/certs/` 下的生成物。
- 仓库卫生测试检查私钥、证件号模式、生成物与目标标识残留。
- 证书与描述文件工具不输出私钥内容；页面构建与启动日志不打印字段值。编辑 token 会嵌入页面并出现在构建/启动输出的编辑 URL 中，请勿公开日志或页面源码。

### Notes

- 本版本仅用于授权的本地 DNS、自签 CA 与 WebView 信任链实验。
- 自动化测试不覆盖真实设备上的描述文件安装、完全信任开关与 Wi-Fi DNS 生效，也不覆盖第三方 App 的端到端行为；本版本未在第三方 App 上做验证，不构成任何第三方流程的结果保证。
