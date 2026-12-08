# jhp-testkit

自包含的实验夹具，用于「好想跑」协议的单变量 A/B 和脱敏报告。

**它不是提交器。** 这个包没有网络代码、没有 token、没有坐标、没有客户端实现；
默认 dry-run，`submission_enabled` 为 `false`，只带一个 `null` adapter。

- 包版本：`0.3.0.dev1`
- 测试通道：`0.3.0-test.1`
- 测试版下载：[`testkit-v0.3.0-test.1`](https://github.com/Knight-ask-art/KnightSportsWorldTool/releases/tag/testkit-v0.3.0-test.1)
- 社区测试说明：[#25](https://github.com/Knight-ask-art/KnightSportsWorldTool/issues/25)
- 许可证：Apache-2.0（见本目录 `LICENSE`）

---

## 为什么自包含

公开仓库的 `main` 是发布页 + 社区文档 + `testkit/`，不包含私有客户端源码。为了避免“开源 SDK 依赖闭源
`replica`”这种不完整状态，这个包只负责：

1. 读内置实验目录（`jhp_testkit/data/experiments.json`）
2. 生成单变量 plan（控制组/实验组）
3. 确定性随机分组
4. 报告脱敏、PII 拦截、schema 校验

真正提交由 `ClientAdapter` 接口承担；社区可以接自己的客户端，或等 app 源码公开后再接。

---

## 安装

```powershell
cd testkit
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
python -m pytest -q
```

也可以从仓库根目录：

```powershell
pip install -e testkit
```

---

## 快速开始

```powershell
cd testkit

python -m jhp_testkit doctor
python -m jhp_testkit experiments

python -m jhp_testkit plan `
  --experiment exp-selruntime `
  --out plan.json

python -m jhp_testkit run --plan plan.json
```

`run` 只调用 `NullAdapter.dry_run()`，打印计划，不发请求。

首次 `plan` 会在 `~/.jhp-testkit/identity.json` 生成随机 tester id 和 salt
（POSIX 0600；Windows 继承用户目录 ACL），后续 `plan`/`report` 自动复用。
可用 `--identity` 指定文件，或 `JHP_TESTKIT_HOME` 改 identity 默认目录（必须是绝对路径）。
显式 `--anonymous-id` 不带 `--identity` 时只用于复现旧 plan（无盐兼容模式）。

提交命令存在，但默认会拒绝（默认 catalog 是 `draft` + `submission_enabled=false`）：

```powershell
python -m jhp_testkit submit --plan plan.json --confirm
# error: submission is disabled in the catalog
```

`submit` 会先检查本地 ledger（默认 `~/.jhp-testkit/ledger.json`，可用 `--ledger`
改路径）：`max_submits`、`cooldown_s`、`daily_cap` 都在 CLI 里执行，不再只靠 adapter。
ledger 只记录 adapter 成功返回的提交。`requires_official_control` 是元数据，由
adapter/operator 自己确认官方控制组。并发 `submit` 通过 `ledger.json.lock` 串行；
锁等待默认 120 秒，可用 `JHP_LEDGER_LOCK_TIMEOUT` 调整。已有 ledger 会在提交前做一次
无操作重写，提前暴露只读/占用问题。

生成单臂脱敏报告（需要 active catalog；默认 catalog 是 draft）：

```powershell
python -m jhp_testkit report `
  --plan plan.json `
  --out report.json `
  --outcome error --error-code 24 --http-status 200 `
  --rrid YOUR_RRID `
  --i-own-account --no-pii
```

`report` 只记录 plan 里被分配的那一个臂；`rrid` 会变成 `rrid_hash`，
未知字段会被丢掉，写盘前做 PII 检查。要贴到公开 issue 时，再加
`--share-aggregate`，表示同意维护者做聚合分析。

`report` 只接受 `active` 实验；默认 catalog 的两个实验都是 `draft`。要演练
`report`，先用自己的 `--catalog` 把目标实验改成 `active`。

`plan` 和 `report` 默认使用同一个本地 identity；`report` 会重新计算哈希和分组，
不一致就拒绝，不信任 plan 里的字符串。`report` 只读取 identity，不会创建；缺失时
先跑一次 `plan`。旧的无盐 plan 需要显式 `--anonymous-id` 且不要带 `--identity`；
用 `--anonymous-id + --identity` 创建的加盐 plan，则用同一个 `--identity` 复现。

---

## 聚合报告

```powershell
python -m jhp_testkit aggregate --reports reports/ --out summary.json
```

`aggregate` 会逐个校验 report schema 和 catalog（`experiment_id`/`variant_id`/
`experiment_hash` 必须匹配）、重新脱敏、按文件内容去重，然后输出按实验与臂的计数
（outcome、error_code、http_status、message_class、policy、is_cheat、距离/步数桶）。
只有 `consent.share_aggregate=true` 的报告进入汇总；false 计入 `withheld`，不参与计数
（`withheld` 只统计通过 schema/catalog 校验的未共享报告）。
输出不含 tester 哈希、rrid 哈希、时间戳或文件路径；无效报告只记 `index` + 原因类别。
`--reports` 可以给多个文件或目录，`--catalog` 可指定实验目录；`--out` 落在输入目录内时
会自动排除上一次的摘要文件。

---

## 实验目录

`jhp_testkit/data/experiments.json` 是默认实验来源；`--catalog` 可以显式覆盖：

```json
{
  "schema": "jhp.testkit.experiments/1",
  "submission_enabled": false,
  "experiments": [
    {
      "id": "exp-selruntime",
      "status": "draft",
      "risk": "low",
      "control": {"body.selRunTime": "actual_duration"},
      "test": {"body.selRunTime": "policy_min"},
      "max_submits": 2,
      "cooldown_s": 600,
      "daily_cap": 3
    }
  ]
}
```

状态：

- `draft`：可以生成 plan，但不应提交。
- `active`：允许提交（仍需 adapter 和 `submission_enabled=true`）。
- `paused` / `retired`：拒绝提交。

当前两个实验都是 `draft`，`submission_enabled=false`。`min_sdk` 会在 `plan`/`run`/
`submit`/`report` 时和当前包版本比较；低于要求直接拒绝。

---

## 分组与匿名身份

`assignment_for(anonymous_id, experiment_id, salt=...)` 用 HMAC-SHA256 前 8 字节取模：

```python
key = bytes.fromhex(salt)
digest = hmac.new(key, f"{anonymous_id}:{experiment_id}".encode(), sha256).digest()
int.from_bytes(digest[:8], "big") % 2
```

省略 salt 时退回旧的无盐 SHA-256。同一 tester + 同一实验 + 同一 salt 的结果稳定；
不同实验会重新分配。`--anonymous-id` 必须是随机 tester id；手机号、邮箱、纯数字会被拒绝。

默认 identity 的 id 形如 `anon-<32 hex>`，salt 是 32 字节随机值；`anonymous_hash()`
用同一 salt 做 HMAC-SHA256，报告里只保留 16 位十六进制前缀。`sha256:` 前缀表示
SHA-256 家族（无盐 SHA-256 或 HMAC-SHA256），不是具体的构造标识。显式 `--anonymous-id`
且不带 `--identity` 时保持旧的无盐哈希，方便复现旧 plan；要加盐就同时给 `--identity`
（identity 文件会保存这个 id 和随机 salt），或省略 `--anonymous-id` 使用自动 identity。

`identity.json` 只在本机使用，POSIX 权限 0600；Windows 继承用户目录 ACL。不要分享、
提交或同步它；删除后下次会生成新 id，旧 plan 和 ledger 记录将无法匹配。

CLI `--assignment` 可以手动覆盖：plan 会记 `assignment: "manual"`，并保留
`deterministic_assignment` 和 `manual_assignment`；`submit` 和 `report` 都会拒绝
manual，避免把人工分组当随机结果提交/汇总。

---

## 报告允许字段

只允许：

- `experiment_id`、`variant_id`、`experiment_hash`、`assignment`
- `tester.anonymous_id`（加盐 HMAC 的 64-bit 前缀，不是匿名保证）、`platform`、`school_tier`
- `result`：`outcome`、`error_code`、`http_status`、`rrid_hash`、
  `duration_ms`、`distance_bucket`、`steps_bucket`、`is_cheat`、`policy`、
  `message_class`
- `consent`：`own_account`、`no_pii`、`share_aggregate`
- `created_at`

不允许：

- token、密码、手机号、uid、账号
- 经纬度、学校名、宿舍、真实轨迹
- IMEI、androidId、MAC、设备指纹、IP
- HAR、原始请求/响应、截图
- 原始服务端 message（只保留 `message_class`）

`redact.py` 会丢掉未知字段；`assert_no_pii()` 会拦截手机号、邮箱、长 hex 串和
畸形哈希。`report` 会从 catalog 重新校验 `experiment_id`/`variant_id`/
`assignment`，不信任 plan 里的自由字符串。`tester.anonymous_id` 由本地 identity
计算，不再对哈希做手机号样启发式（避免随机哈希误伤）；原始手机号/邮箱仍在输入和
`assert_no_pii()` 层拒绝。

---

## Adapter 接口

```python
from jhp_testkit.adapter import ClientAdapter


class MyAdapter:
    name = "my-client"

    def dry_run(self, plan: dict) -> dict:
        ...

    def submit(self, plan: dict, *, confirm: bool) -> dict:
        ...
```

核心只带 `NullAdapter`；CLI 目前也只加载 `null`，`--adapter my-client` 会报错。
要接真实客户端，把 testkit 当库用：自己实例化 adapter、调用 `dry_run()`/
`submit()`，不要把 adapter 注册进这个公开 CLI。

接客户端时：

1. 不要在本仓库里放 token、账号、坐标。
2. `submit()` 成功必须返回 `{"submitted": true, "outcome": "success|error|unknown|submitted"}`；
   失败抛 `AdapterError` 或返回 `{"submitted": false}`；CLI 只记录 `submitted=true`。
3. `submit()` 仍应检查 `confirm`、实验状态和外部额度；CLI 的 ledger 只是一道本地闸门。
4. 失败时返回结构化错误码，不要把原始请求写进日志。
5. 先跑 `doctor` 和 `run`，确认 plan 形状。

---

## 安全边界

- 默认 dry-run；没有网络代码。
- `submission_enabled=false`；`submit` 默认拒绝。
- 本地 ledger 执行 `max_submits`/`cooldown_s`/`daily_cap`；`--ledger` 可改路径；`.lock` 串行化并发提交。
- 本地 identity 保存随机/显式 id + salt（POSIX 0600；Windows 继承用户目录 ACL），不进入 plan/report；删除后旧 plan 无法匹配。
- 一次只改一个变量；控制组/实验组由实验定义。
- 报告写盘前脱敏；PII 直接报错。
- `aggregate` 只输出计数，不含 tester/rrid 哈希、时间戳或文件路径。
- 不收集任何可直接识别个人身份的数据。
- 测试版可能失败、可能被标记；不保证成绩有效。

---

## 开发

```powershell
cd testkit
python -m pytest -q
ruff check .
```

模块：

| 文件 | 职责 |
|---|---|
| `jhp_testkit/experiment.py` | 实验目录、校验、状态 |
| `jhp_testkit/identity.py` | 本地随机身份、salt、权限 |
| `jhp_testkit/assignment.py` | 确定性分组、加盐哈希 |
| `jhp_testkit/patch.py` | 点路径 patch |
| `jhp_testkit/redact.py` | 允许列表、哈希、PII 拦截 |
| `jhp_testkit/report.py` | 报告校验与写盘 |
| `jhp_testkit/aggregate.py` | 报告聚合、去重、无哈希摘要 |
| `jhp_testkit/ledger.py` | 本地提交限额 ledger |
| `jhp_testkit/adapter.py` | 客户端边界；默认 `NullAdapter` |
| `jhp_testkit/cli.py` | doctor / experiments / plan / run / submit / report |

---

## 版本与发布

- 包版本：`0.3.0.dev1`；测试通道：`0.3.0-test.N`。约定 `devN` 对应 `test.N`，不要用同一个 wheel 发两个通道。
- 发布：GitHub **pre-release**，tag `testkit-v0.3.0-test.N`，附 wheel/sdist + SHA256。
- 稳定版更新器必须忽略 `testkit-*` tag；testkit 不自动更新。
- 每次发布前：CI 全绿、隐私 review、dry-run 冒烟、`CHANGELOG.md` 更新。

---

## 联系

- GitHub Issues：仓库 Issues 页
- 邮箱：`knightaskx@gmail.com`
- QQ 群：软件「设置 → 关于 → 加入 QQ 群」（加群暗号：皮卡丘）
- 安全漏洞：走仓库 Security → Report a vulnerability，或私密邮件；不要开公开 issue
