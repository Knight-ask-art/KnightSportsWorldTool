# 贡献指南

感谢你愿意帮「好想跑」。这个项目同时是一个协议研究工具和一个真实提交客户端，
所以贡献规则比普通项目更严格：**正确、可复核、不伤害用户**优先于速度。

> 说明：本仓库 `main` 目前是发布页（`README.md`、`assets/`、`latest.json`）。
> `testkit/` 是自包含的测试 SDK 核心，不依赖私有客户端；完整 app 源码会在后续 PR 进入。
> 下面的 `app/` 开发步骤以完整源码进入后的目录布局为准；`testkit/` 现在就可以开发。

## 先读这些

- [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md)
- [`SECURITY.md`](SECURITY.md)
- [`GOVERNANCE.md`](GOVERNANCE.md)
- [`CONTACT.md`](CONTACT.md)

## 许可证

本项目使用 **Apache-2.0**。你提交的 PR 默认按 Apache-2.0 授权（Apache-2.0
第 5 节）。如果你代表的组织需要单独的贡献协议，请先发邮件到
`knightaskx@gmail.com`。

## 先开 issue，再写大改动

以下改动必须先开 issue 或 `experiment-proposal`，得到维护者确认后再写代码：

- 修改提交体、请求头、签名、OBS。
- 新增实验变量或改变实验分配。
- 修改默认 profile、默认版本号、默认提交行为。
- 新增网络端点、依赖、构建步骤。
- 修改脱敏、限额、停止规则。

小修复（错别字、文档、测试、明显的 bug）可以直接提 PR。

## 开发环境

源码进入本仓库后，目录结构为 `app/`。要求：

- Windows 10/11（主目标）
- Python 3.11+
- Git

```powershell
cd app
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
python -m pytest tests -q
ruff check .
```

只跑定向测试：

```powershell
python -m pytest tests\test_rundata_variation.py tests\test_v012.py -q
```

## 测试 SDK 开发

`testkit/` 是独立的 Python 包，不依赖 `app/` 或 `replica`：

```powershell
cd testkit
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
python -m pytest -q
ruff check .
```

改 `testkit/` 时：

- 提交前必须跑 `pytest` 和 `ruff`。
- 新增报告字段必须先加 allowlist 和 schema，再写代码。
- 不允许在 `testkit/` 里加网络代码、token、账号、坐标。
- 不允许删除 `dry-run`、`--confirm`、PII 拦截、实验状态检查。

## 提交前检查

- [ ] 新增/修改行为有测试，或说明为什么不需要。
- [ ] `python -m pytest tests -q` 通过。
- [ ] `ruff check .` 通过。
- [ ] 没有 token、账号、坐标、设备指纹、HAR、真实回执。
- [ ] 没有改变默认行为，或已经在 issue 里单独批准。
- [ ] 没有削弱 `dry-run`、`--confirm`、冷却、限额、脱敏、停止规则。
- [ ] 文档已更新（`docs/` 或 `README.md`）。
- [ ] 新增实验有 dex 依据、控制组/实验组、风险、停止规则。

## PR 规则

- 一个 PR 只做一件事；不要把重构、格式化、功能混在一起。
- 标题写清楚范围，例如 `fix(header): keep 7.4.0 tokenSign order`。
- 描述里写：问题、证据、改了什么、怎么验证、回滚方式。
- 敏感路径需要 2 个 approve：`testkit/jhp_testkit/redact.py`、
  `testkit/jhp_testkit/report.py`、`testkit/jhp_testkit/adapter.py`、
  `testkit/jhp_testkit/experiment.py`、`.github/workflows/`。
- 不接受直接 push 到 `main`。

## 不接受的内容

- 自动提交、批量提交、账号池、代理轮换。
- 绕过验证码、人脸、设备校验。
- 新增遥测/上报端点，除非单独隐私 review。
- 删除或放宽安全限制。
- 把默认 profile 改成 7.4.30。
- 包含真实用户数据的测试、日志、截图、HAR。
- 商业代跑、倒卖、付费引流。

## 实验提案

新实验用 `.github/ISSUE_TEMPLATE/experiment-proposal.yml`，必须写：

1. 假设是什么。
2. 7.4.30 dex 的位置或回执依据。
3. 控制组和实验组分别改什么。
4. 风险（账号、服务端、隐私）。
5. 停止规则。
6. 预期样本量和分层。

通过后，PR 增加 `variants.py` 条目、`experiments.json` 条目、测试和文档；
合并后状态为 `draft`，维护者改成 `active` 才生效。

## 审查与响应

- 维护者会尽量在 7 天内给第一次反馈。
- 安全漏洞走 `SECURITY.md`，不要开公开 issue。
- 情绪化、人身攻击、泄露他人信息的 PR/issue 会被关闭。

## 联系方式

- GitHub Issues：仓库 Issues 页
- 邮箱：`knightaskx@gmail.com`
- QQ 群：软件「设置 → 关于 → 加入 QQ 群」（加群暗号：皮卡丘）
