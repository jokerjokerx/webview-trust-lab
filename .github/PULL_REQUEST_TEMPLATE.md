# Pull Request / 合并请求

感谢贡献！请保持 PR 小而聚焦；文档、测试、兼容性与脱敏示例同样受欢迎。

## 变更摘要 / Summary

- 
- 

## 变更类型 / Type of change

- [ ] 文档（README / docs / 注释）
- [ ] Bug 修复
- [ ] 测试 / 仓库卫生检查
- [ ] 兼容性（OS / Python / iOS 版本）
- [ ] 新功能或新实验场景（请先开 issue 讨论边界）
- [ ] 其他：

## 关联 Issue / Related issue

Fixes #

## 验证 / Verification

请列出实际执行过的命令与结果（失败也如实写）：

```text
python -m pip install -r requirements.txt
python tools/setup.py
lan\start.bat
python tests/run_all.py
```

- 结果：
- 未覆盖/未验证的部分：

## 边界与隐私检查 / Scope & privacy checklist

- [ ] 变更只面向**授权测试设备与本地/测试网络**，不包含用于生产环境或他人在线设备的指导。
- [ ] 不新增、不暴露真实个人信息、证件号、学校、照片、账号信息或真实用户数据。
- [ ] 不提交 `data.json`、`lan/certs/`、`lan/index.html`、`lan/.edit_token`、真实证书/私钥、token、完整内网地址或任何联系方式。
- [ ] 没有结果承诺或认证相关暗示；只描述本地 DNS、自签 CA 与 WebView 的信任链边界。
- [ ] 新增/修改的命令与文档、实际脚本一致；必要时同步 README、docs 与 CHANGELOG。
- [ ] 未声称测试通过而实际未运行；未写未验证的数据、用户量或截图。
- [ ] 未加入刷 star/互赞/诱导或任何形式的自动互动内容。

## 说明 / Notes for reviewers

> 如何测试、有何取舍、是否影响现有环境（端口 53/80/443、Wi-Fi DNS、描述文件与信任设置）以及回滚方式。

## 许可 / License

- [ ] 我同意本次贡献按仓库的 MIT License 发布。
