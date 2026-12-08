# Changelog

本项目从本次开源起使用本文件记录变更。

## [Unreleased]

### Added

- Apache-2.0 `LICENSE` 与 `NOTICE`。
- 贡献指南、行为准则、安全策略、治理、支持与联系文档。
- GitHub issue/PR 模板与 CODEOWNERS。
- `testkit/` 自包含实验核心：experiments、plan、assignment、patch、redact、report、null adapter、CLI、schema、测试。
- `testkit` hardening：单臂 `result` 报告、catalog/plan 交叉校验、`experiment_hash`、数值/桶字段上限、对象 patch/跨臂重叠拒绝、raw `--anonymous-id` 绑定。
- `testkit` CI：Python 3.11/3.12/3.13、ruff、pytest、wheel 干净安装与 `report` schema 冒烟。
- `testkit` limits：本地 ledger 执行 `max_submits`/`cooldown_s`/`daily_cap`；`.lock` 串行化并发提交，已有 ledger 预检重写；`min_sdk` 做版本比较；`requires_official_control` 仍是 adapter/operator 确认的元数据。
- `testkit` identity：首次 `plan` 生成并持久化随机 `anonymous_id` + per-install salt（POSIX 0600；Windows 继承用户目录 ACL），`anonymous_hash`/`assignment_for` 支持 HMAC-SHA256 加盐；显式 `--anonymous-id` 且不带 `--identity` 时保持无盐兼容，`--identity`/`JHP_TESTKIT_HOME` 可改路径。
- `testkit` identity fix：`anon-<hex>` 生成 id 不再被手机号启发式误判；`tester.anonymous_id` 的哈希不再做手机号样硬拒绝（`rrid_hash` 检查保留），避免随机/加盐哈希的固定误伤。
- `testkit` aggregate：新增 `aggregate` 命令，校验 schema/catalog、脱敏/去重 report，只汇总 `share_aggregate=true` 的报告，按实验与臂输出计数，不含 tester/rrid 哈希、时间戳或文件路径。

### Notes

- 本仓库 `main` 目前是发布页 + 社区文档 + `testkit/`；app 源码暂不在此仓库。
- 稳定版 `0.2.5` 行为不变；任何默认行为变更仍需单独批准。
- `testkit` 仍是 pre-release，`submission_enabled=false`，默认 dry-run。
