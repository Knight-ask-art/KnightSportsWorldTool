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

- 日常改动：lazy consensus。PR 有 1 个 maintainer approve 且 CI 通过即可合并。
- 敏感路径：2 个 approve（至少 1 个 maintainer）。
- 默认行为、版本号、发布：maintainer 明确批准。
- 实验启停：maintainer 可以单方面暂停/退役；恢复需要说明原因。
- 争议：先回到证据（dex/回执），无法一致时由 maintainer 决定并记录在
  `docs/decisions.md`。

## 敏感路径

以下路径需要 2 个 approve，且不能由单人直接 push：

- `testkit/transport/`
- `testkit/redact.py`
- `testkit/report.py`
- `.github/workflows/`
- `scripts/release*`
- 任何涉及签名、密钥、提交体、请求头的文件

## 实验生命周期

```text
draft -> active -> paused -> retired
```

- `draft`：代码合并，但 SDK 不提供提交。
- `active`：维护者确认 dex 依据、风险、停止规则后开启。
- `paused`：出现账号风险、隐私问题、服务端异常、样本偏差时暂停。
- `retired`：结论已定或变量无效，保留代码但不再收集。

暂停/退役只改 `testkit/experiments.json`，不需要发新版 SDK。

## 发布

- 稳定版：`0.2.5` 起，只有 maintainer 能批准和打 tag。
- 测试 SDK：`0.3.0-test.N`，maintainer 批准后发 GitHub Release。
- 发布前必须：CI 全绿、隐私 review、dry-run 冒烟、CHANGELOG 更新。
- 发布后必须：附 SHA256、说明回滚方式、不自动更新。

## 成为维护者

持续贡献 3 个月以上、熟悉协议与安全边界、有 2 个现有 maintainer 提名，
可以成为 maintainer。重点是判断力和责任感，不是提交数量。

## 利益冲突

- 不得利用项目做商业代跑、倒卖、付费引流。
- 不得隐瞒与目标软件/学校的利益关系。
- 发现冲突时主动回避相关 PR/实验决策。

## 联系方式

- GitHub Issues：仓库 Issues 页
- 邮箱：`knightaskx@gmail.com`
- QQ 群：软件「设置 → 关于 → 加入 QQ 群」（加群暗号：皮卡丘）
