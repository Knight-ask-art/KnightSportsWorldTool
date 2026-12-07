# 治理

## 角色

| 角色 | 职责 | 产生方式 |
|---|---|---|
| Maintainer | 合并、发布、实验启停、安全响应、最终决策 | 现有维护者邀请 |
| Reviewer | 代码/隐私/协议 review | 贡献者申请，维护者确认 |
| Triager | issue 分类、报告初筛、重复标记 | 贡献者申请 |
| Contributor | 代码、文档、测试、报告 | 任何人 |
| Tester | 本人账号、按协议提交、回传脱敏报告 | 任何人 |

## 决策

- 日常改动：lazy consensus。目标 1 个 maintainer approve + CI；当前单人维护期由
  maintainer 自查 + CI + PR 留痕，有 reviewer 后恢复 1 approve。
- 敏感路径：目标 2 个 approve（至少 1 个 maintainer）。
- **当前现实**：只有 1 名 maintainer，没有第二 reviewer，`main` 分支保护尚未启用。
  在招到 reviewer 前，敏感路径由 maintainer 自查 + CI + PR 留痕；**不要声称已执行
  1 maintainer + 1 reviewer**。首个 testkit 公开测试版前至少招 1 名 reviewer。
- 分支保护（PR + CI）启用后，直接 push 到 `main` 才真正被禁止；在启用前不要把它
  写成已执行的事实。
- 默认行为、版本号、发布：maintainer 明确批准。
- 实验启停：maintainer 可以单方面暂停/退役；恢复需要说明原因。
- 争议：先回到证据（dex/回执），无法一致时由 maintainer 决定并记录在
  `CHANGELOG.md` 或 issue。

## 敏感路径

以下路径需要额外 review，目标是 2 个 approve、不能由单人直接 push；当前单人
维护期由 maintainer + CI + PR 留痕，招到 reviewer 后执行 1 maintainer + 1 reviewer：

- `testkit/jhp_testkit/redact.py`
- `testkit/jhp_testkit/report.py`
- `testkit/jhp_testkit/adapter.py`
- `testkit/jhp_testkit/experiment.py`
- `testkit/jhp_testkit/cli.py`
- `testkit/jhp_testkit/data/experiments.json`
- `testkit/jhp_testkit/data/schema/*.json`
- `.github/workflows/`
- `GOVERNANCE.md` / `SECURITY.md` / `CONTRIBUTING.md`
- 任何涉及签名、密钥、提交体、请求头的文件

## 实验生命周期

```text
draft -> active -> paused -> retired
```

- `draft`：代码合并，但 SDK 不提供提交。
- `active`：维护者确认 dex 依据、风险、停止规则后开启。
- `paused`：出现账号风险、隐私问题、服务端异常、样本偏差时暂停。
- `retired`：结论已定或变量无效，保留代码但不再收集。

**暂停不是即时远程 kill switch。** catalog 打包在 wheel 里，testkit 没有网络/自动
更新；暂停/退役需要：

1. 修改 `testkit/jhp_testkit/data/experiments.json` 并合并；
2. 发布新的 `0.3.0-test.N` pre-release；或
3. 在 release notes 提供一份新 catalog，让测试者用 `--catalog` 加载。

已安装的旧 SDK 不会自动停止提交。要真正做到“暂停即生效”，必须接一个受信任的
远程配置或签名 catalog；在实现之前，不要把“暂停”说成立即生效。

## 发布

- 稳定版：`0.2.5` 起，只有 maintainer 能批准和打 tag。
- 测试 SDK：包版本 `0.3.0.dev1`，测试通道 `0.3.0-test.N`；tag 用
  `testkit-v0.3.0-test.N`，发 GitHub **pre-release**，附 wheel/sdist + SHA256。
- 稳定版更新器必须忽略 `testkit-*` tag；testkit 不自动更新。
- 发布前必须：CI 全绿、隐私 review、dry-run 冒烟、CHANGELOG 更新。
- 发布后必须：附 SHA256、说明回滚方式、不自动更新。

## 成为维护者

持续贡献 3 个月以上、熟悉协议与安全边界、有 2 个现有 maintainer 提名，
可以成为 maintainer。重点是判断力和责任感，不是提交数量。

当前只有 1 名 maintainer 时，过渡规则：由该 maintainer 邀请 1 名 reviewer
参与至少 3 个月，之后由 maintainer + reviewer 联合推荐成为第二 maintainer；
第二 maintainer 到位后恢复 2 名提名规则。

## 利益冲突

- 不得利用项目做商业代跑、倒卖、付费引流。
- 不得隐瞒与目标软件/学校的利益关系。
- 发现冲突时主动回避相关 PR/实验决策。

## 联系方式

- GitHub Issues：仓库 Issues 页
- 邮箱：`knightaskx@gmail.com`
- QQ 群：软件「设置 → 关于 → 加入 QQ 群」（加群暗号：皮卡丘）
