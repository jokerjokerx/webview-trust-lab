# 贡献指南

感谢愿意改进「学生认证 WebView 信任链实验室」！请保持改动小而聚焦；文档、测试、兼容性和脱敏示例同样重要。

## 开始之前

- 有较大改动（新工具、新端点、证书策略变化）请先开 Issue 讨论目标与边界，再提交 PR。
- 先阅读 [README.md](README.md)、[docs/architecture.md](docs/architecture.md) 与 [SECURITY.md](SECURITY.md)。
- 本项目只用于授权的本地实验环境；请勿提交任何规避第三方校验、伪造身份或针对真实平台/设备的内容。

## 本地验证

```bat
python -m pip install -r requirements.txt
python tools/setup.py
python tests/run_all.py
```

`python tests/run_all.py` 是唯一必需的测试入口；它不访问公网、不修改仓库中的生成物。提交前请确保测试通过，并在 PR 中如实写出执行过的命令与结果（包括未覆盖的部分）。

## 代码约定

- 服务端（`lan/webview_lan.py`）只使用 Python 标准库；`tools/` 与证书相关测试可使用 `cryptography`（见 `requirements.txt`），新增第三方依赖需说明理由。
- 支持 Python ≥ 3.10；新增代码需兼容 Windows、Linux 与 macOS。
- 域名列表、CA 名称、叶证书 CN、有效期等常量集中在 `lan/site_config.py`，不要在多个文件里复制。
- 不要打印或记录私钥、完整个人数据与页面字段值；编辑 token 会嵌入页面并出现在构建/启动输出的编辑 URL 中，请勿公开日志或页面源码，访问日志不记录查询串。
- 证书、描述文件与页面构建的错误信息应清晰、可操作，不要输出堆栈到普通输出。
- 文档与注释使用中文；标识符与命令保持原样。

## 隐私与命名红线

提交内容（代码、测试、数据、文档、截图、Issue、PR）中：

- 不出现真实平台/机构名称、真实域名、真实个人信息、证件号、学校、照片、账号、token 或任何私钥；
- 使用 `example.test` 域名与 `Demo` 数据；示例数据只包含虚构值；
- 不写结果承诺或保证性表述；只描述本地 DNS、自签 CA 与 WebView 的信任链边界；
- 新命令、端点、文件名必须与文档一致；不要留下占位符；
- 不提交生成物：`data.json`、`lan/index.html`、`lan/.edit_token`、`lan/certs/` 下的文件。

## 测试

- 新功能应同时补充测试；测试放在 `tests/` 下，由 `tests/run_all.py` 统一发现。
- 测试必须离线运行，使用临时目录与随机高端口，不依赖管理员权限与真实设备。
- 涉及设备端行为的结论如果无法自动化，请在文档中明确标注为“实验观察”，不要写成测试通过。

## 提交与 PR

1. 从最新默认分支创建分支；
2. 保持提交聚焦，写清楚“为什么”；
3. 填写 PR 模板中的变更摘要、验证结果与检查项；
4. 确认 `python tests/run_all.py` 通过；文档变更请附上修改的章节。

## 许可

提交贡献即表示同意按本仓库的 [MIT License](LICENSE) 发布。
