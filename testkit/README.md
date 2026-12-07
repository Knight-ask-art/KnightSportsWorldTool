# jhp-testkit

自包含的实验夹具，用于「好想跑」协议的单变量 A/B 和脱敏报告。

**它不是提交器。** 这个包没有网络代码、没有 token、没有坐标、没有客户端实现；
默认 dry-run，`submission_enabled` 为 `false`，只带一个 `null` adapter。

- 包版本：`0.3.0.dev1`
- 测试通道：`0.3.0-test.1`
- 许可证：Apache-2.0（见本目录 `LICENSE`）

---

## 为什么自包含

公开仓库的 `main` 只放发布页，不包含私有客户端源码。为了避免“开源 SDK 依赖闭源
`replica`”这种不完整状态，这个包只负责：

1. 读内置实验目录（`jhp_testkit/data/experiments.json`）
2. 生成单变量 plan（控制组/实验组）
3. 确定性随机分组
4. 报告脱敏、PII 拦截、schema 校验

真正提交由 `ClientAdapter` 接口承担；社区可以接自己的客户端，或者等私有源码进入
公开仓库后再接。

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
  --anonymous-id local-tester-1 `
  --out plan.json

python -m jhp_testkit run --plan plan.json
```

`run` 只调用 `NullAdapter.dry_run()`，打印计划，不发请求。

提交命令存在，但默认会拒绝：

```powershell
python -m jhp_testkit submit --plan plan.json --confirm
# error: no client adapter is configured; this testkit build is dry-run only
```

生成脱敏报告：

```powershell
python -m jhp_testkit report `
  --plan plan.json `
  --out report.json `
  --control-outcome error --control-error 24 --control-http 200 `
  --test-outcome success --test-http 200 --test-rrid <rrid> `
  --i-own-account --no-pii
```

`report` 会把 `rrid` 变成 `rrid_hash`，丢掉未知字段，并在写盘前做 PII 检查。

---

## 实验目录

`jhp_testkit/data/experiments.json` 是唯一的实验来源：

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

当前两个实验都是 `draft`，`submission_enabled=false`。

---

## 分组

`assignment_for(anonymous_id, experiment_id)` 用 SHA-256 前 8 字节取模：

```text
sha256("<anonymous_id>:<experiment_id>")[:8] % 2
```

同一 tester + 同一实验的结果稳定；不同实验会重新分配。CLI `--assignment` 可以
手动覆盖：plan 会记 `assignment: "manual"`，并保留 `deterministic_assignment` 和
`manual_assignment`；`submit` 会拒绝 manual，避免把人工分组当随机结果提交。

---

## 报告允许字段

只允许：

- `experiment_id`、`variant_id`、`assignment`
- `tester.anonymous_id`（SHA-256 短哈希）、`platform`、`school_tier`
- `control` / `test`：`outcome`、`error_code`、`http_status`、`rrid_hash`、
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

`redact.py` 会丢掉未知字段；`assert_no_pii()` 会拦截手机号、邮箱和长 hex 串。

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

核心只带 `NullAdapter`。如果你要接自己的客户端：

1. 不要在本仓库里放 token、账号、坐标。
2. `submit()` 必须检查 `confirm`、冷却、每日上限、实验状态。
3. 失败时返回结构化错误码，不要把原始请求写进日志。
4. 先跑 `doctor` 和 `run`，确认 plan 形状。

---

## 安全边界

- 默认 dry-run；没有网络代码。
- `submission_enabled=false`；`submit` 默认拒绝。
- 一次只改一个变量；控制组/实验组由实验定义。
- 报告写盘前脱敏；PII 直接报错。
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
| `jhp_testkit/assignment.py` | 确定性分组 |
| `jhp_testkit/patch.py` | 点路径 patch |
| `jhp_testkit/redact.py` | 允许列表、哈希、PII 拦截 |
| `jhp_testkit/report.py` | 报告校验与写盘 |
| `jhp_testkit/adapter.py` | 客户端边界；默认 `NullAdapter` |
| `jhp_testkit/cli.py` | doctor / experiments / plan / run / submit / report |

---

## 联系

- GitHub Issues：仓库 Issues 页
- 邮箱：`knightaskx@gmail.com`
- QQ 群：软件「设置 → 关于 → 加入 QQ 群」（加群暗号：皮卡丘）
- 安全漏洞：走私密邮件，不要开公开 issue
