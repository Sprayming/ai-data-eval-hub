# AI Data Eval Gate · 评测门禁

把多个独立 AI 项目最缺的一件事收口：**效果可信**。各项目怎么跑评测自己决定，
本仓库只认「命令 + 产物 + adapter」——产物翻译成统一契约，再统一做基线对比、门禁与趋势。

```bash
evalgate run --all        # 跑全部套件，出统一报告
evalgate gate --all       # 指标退化/指标消失/数据集变更则退出码 1（CI 用）
evalgate trend            # 最近若干次运行的指标走势（读 history/，不跑评测）

./scripts/ci.sh           # 本地跑回归门禁和单元测试
```

## 它不是什么

**不是评测 SaaS。** 没有并发调度、没有 Web 服务，报告是静态 HTML。命令行契约稳定之后，
才值得增加 API 和页面。

**不做数据治理。** 数据资产的登记、版本、质量与口径由各项目/独立仓库自己负责；
本仓库只消费它们已经产出的评测产物，负责「这次分数能不能信、有没有退化」。

**不统一执行。** 三套评测的执行逻辑完全不同（规则分类器 / RAGAS 采样 / SQL 执行结果比对），
强行统一执行是灾难；能统一的只有产物。

## 架构

```
                     contracts/
        eval_run.schema.json · eval_case.schema.json
                          │
                          ▼
              ┌───────────────────────────┐
              │ evalgate（评测门禁）        │
              │                           │
              │ adapters  翻译各项目产物    │
              │ providers 指标由谁算出      │
              │ run       评测 + 固化配置   │
              │ gate/trend 门禁与趋势       │
              └─────────────┬─────────────┘
                            ▼
                 reports/ baselines/ history/
                 summary.html
```

每次运行的产物都必须先过 `eval_run.schema.json`：字段固定，下游的基线对比、门禁与报告
只认这一种结构，加项目不改代码，只加 adapter 和一行套件配置。

当前实际对齐的套件（`baselines/*.json`）：

| 套件 | 项目 | 评测集 | 指标 |
|---|---|---|---|
| `driver.intent` | driver-coupon-refund-agent | 56 条意图样本 | accuracy / macro_f1 / latency_p95_ms / error_rate |
| `rag.ragas` | rag-knowledge-base | 31 条金标问答 | faithfulness / answer_relevancy / context_precision / context_recall |
| `ride.nl2sql` | ride-nl2sql-java | 10 条 NL2SQL | gold_pass_rate / execution_accuracy / semantic_accuracy / semantic_coverage |
| `ride.nl2sql_e2e` | ride-nl2sql-java | 同上 | 同上，但调用真实服务与模型，`execution_accuracy` 必须非空 |
| `ride.nl2sql_python_e2e` | ride-nl2sql-python | 同上 | execution_accuracy / e2e_pass_rate / stage_accuracy |
| `ride.data_quality` | ride-data-platform | 27 条质量规则 · 按天分区 | pass_rate / failed_rules / block_failed / new_failures |

## 目录

```
contracts/                 统一产物契约（run / case）
evalgate/                  评测门禁
  adapters/                driver_intent · rag_ragas · ride_nl2sql · ride_nl2sql_python · data_platform
  providers/               指标提供方：base · deepeval（裁判型）
  cli.py                   run / gate / compare / trend
  gate.py  report.py  registry.py  schema.py
suites.yaml                评测套件注册表（命令 + 产物 + adapter）
baselines/                 每个套件一份基线（入库）
history/                   每次运行一行，只留指标值与数据集指纹（入库，CI 靠它复现门禁）
reports/                   每次运行产物与汇总报告（不入库）
scripts/ci.sh              本地一键回归
.github/workflows/ci.yml   仓库 CI（只跑不依赖兄弟仓库的检查）
```

## 快速开始

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt

.venv/bin/python -m evalgate.cli run --all     # 跑全部套件并出汇总报告
.venv/bin/python -m evalgate.cli gate --all    # 按基线判定
```

`suites.yaml` 里 `command` 为空时只读既有产物，非空时先跑命令再生产物——
「只想看报告」和「必须重跑」是同一个入口。换评测实现不用改框架。

### 实验配置：指标变化要能归因

每次 `run` 都会把实际执行的适配器与参数固化进产物：

```json
{
  "experiment": {
    "config": {
      "adapter": "ride_nl2sql",
      "artifact": "eval/nl2sql/reports/latest.json",
      "command": ".venv/bin/python eval/nl2sql/run_eval.py --seed 42",
      "options": {"seed": 42}
    }
  }
}
```

产物还保存 `model`、`git_rev`、`dataset` 与 `per_case`。由此可以区分指标变化
究竟来自题目、模型、代码还是运行参数。`project_path` 这类机器相关的绝对路径
会被剔除，保证入库产物可复现。

### 门禁的五条规则

| 情况 | 判定 | 理由 |
|---|---|---|
| 指标退化超过容差 | **regressed** | 确定性指标用 `\|基线值\| × tolerance`，裁判型指标用绝对容差 |
| 指标键**消失** | **missing** | 适配器不再产出，只遍历本次指标的实现会静默放行 |
| 指标值为 `null` | skipped | 本次确实没算（如 ride 的 `gold_only` 模式），不误判为 0 |
| 指标值为 `null` 但声明了 `required_non_null` | **unproduced** | 真实评测没跑起来，不能当成「跳过」放行 |
| 数据集指纹/版本变化 | **dataset_changed** | 换数据后的涨跌不能归因于代码；`--allow-dataset-change` 降级为提示 |

`suites.yaml` 里可以用 `required_non_null` 声明「发布门禁必须有值」的指标。当前只有
`ride.nl2sql_e2e` 使用它：`execution_accuracy` 为空说明模型没真正跑起来，必须拦截。

另外基线里记着 `git_rev`，与本次不同时只提示 `stale_baseline`，不拦截——正常迭代必然不同，
但拿三个月前的基线卡今天的代码，结论需要人看一眼。

实测：把 accuracy 从 0.9821 改到 0.9018，`gate` 返回 `regressed` 且退出码 1；
把某指标的键删掉，返回 `missing` 且退出码 1。

### gold_only 与 end_to_end：同一份题库的两种测法

| 模式 | 跑什么 | 回答什么问题 | 需要模型 |
|---|---|---|---|
| `ride.nl2sql` | 题目自带的标准 SQL | 题库和当前数据是否仍然自洽 | 否 |
| `ride.nl2sql_e2e` | 调用 Java 服务，由模型产出计划并执行 | 模型答得对不对 | 是 |

`gold_only` 的 `execution_accuracy` 恒为 `null`（本来就没跑模型），所以它在门禁里是
`skipped`；`end_to_end` 下该指标才有值，并且被 `required_non_null` 强制要求非空。

端到端脚本的退出码只表示「这一轮评测有没有跑完」，不表示「分数是否达标」——否则中台
永远读不到失败产物，也就无法记录和拦截退化。达标判定统一交给 `gate`。

### 历史与趋势：不重跑评测也能复现门禁

每次 `run` 会往 `history/<suite>.jsonl` 追加一行，只留指标值与数据集指纹：

```json
{"run_id":"20261120T071137-driver.intent","git_rev":"8ec1d3b",
 "dataset_sha256":"53b0679aba7ac94c","metrics":{"accuracy":0.9821,"macro_f1":0.9813}}
```

`evalgate trend` 直接读它打印走势；`evalgate gate --from-history` 把最后一行当成
「本次运行」，配合入库的 baselines 就能在 CI 里判定，不用重新跑三个项目。

为什么 history 入库、reports 不入库：reports 是含逐条样本的完整产物，可重建；
history 是压缩后的结论证据，入库后 CI 才能复现门禁判定。数据集指纹变化时
`trend` 会直接提示「前后数值不可直接比较」，避免把换数据当成模型变好。

## 指标提供方：本地确定性 vs 裁判型

中台不实现指标，只定义「指标由谁算出、算出的分怎么被信任」。`evalgate/providers/`
是这一层的入口，当前登记了 `deepeval`（裁判型），后续加 RAGAS、自研 judge 都只加一行注册。

两类指标的区别只有一件事：**同一条用例跑两次，分数会不会变。**

| 类型 | 举例 | 容差来源 | 说明 |
|---|---|---|---|
| `deterministic` | accuracy、SQL 执行率、p95 延迟 | `\|基线值\| × tolerance`（默认 2%） | 不写 `kind` 时的默认值，历史行为完全不变 |
| `judge` | faithfulness、answer_relevancy、G-Eval | 绝对容差（默认 0.10） | LLM 当裁判本身有方差，用 2% 会天天误报退化 |

产物里只要标了 `kind`，门禁会自动切容差，`--judge-tolerance` 可临时调宽：

```json
"metrics": {
  "faithfulness": {"value": 0.86, "higher_is_better": true,
                   "provider": "deepeval", "kind": "judge", "model": "qwen3-8b"},
  "accuracy":     {"value": 0.9821, "higher_is_better": true}
}
```

`per_case` 支持逐条分数，用于回答「第几条挂了」：

```json
"per_case": [{"case_id": "q7", "passed": false,
              "scores": {"faithfulness": 0.42},
              "detail": {"reason": "检索片段不支撑结论"}}]
```

判分失败的用例分数记 `null`，**不按 0 分参与汇总**——否则一条超时就会把整体
分数拉低，看起来像模型退化。

```bash
.venv/bin/python -m evalgate.cli gate --all --judge-tolerance 0.15
```

装裁判依赖（可选，且**要求 Python ≥ 3.10**）：

```bash
pip install -r requirements-deepeval.txt
# deepeval 走 OpenAI 兼容协议，用现成模型端点即可
export OPENAI_API_KEY=...  OPENAI_BASE_URL=https://api.siliconflow.cn/v1
```

两个环境相关的坑，实测确认过：

- deepeval 4.x 在 Python 3.9 上 import 就崩（`X | Y` 类型别名），**并在 pytest 收集阶段直接失败**，
  因为它会注册 pytest 插件。3.9 环境不要装，装了要先 `pip uninstall deepeval`。
- 裁判指标构造时就会初始化模型，缺 key 会在 `score()` 里被翻译成
  `ProviderUnavailable`（带修复提示），不会让原始异常裸奔。

真实跑一次的实测输出（DeepSeek 当裁判，threshold=0.7）：

```
good-1  score=1.0    passed=True   无矛盾，忠实于检索片段
bad-1   score=0.6667 passed=False  声称"任何情况全额退款"，与规则矛盾
汇总 value=0.5 mean_score=0.8333 失败用例=['bad-1']
```

### 和 DeepEval 的分工：它算分，我们判断这个分能不能信

DeepEval 是一个**评测库**：内置十几类指标（faithfulness / answer_relevancy / G-Eval /
hallucination …），以 pytest 风格断言「这一次答得好不好」。它不解决「上周 0.86、这周 0.84
算不算退化」，也不记录这次分数是在哪份题目、哪个 commit、哪套参数下测出来的。

所以两者不是替代关系，是上下游：

| 维度 | DeepEval | evalgate（本仓库） |
|---|---|---|
| 定位 | 指标实现 + 单次评测 | 产物契约 + 基线对比 + 回归门禁 |
| 入口 | pytest 测试文件 / `deepeval evaluate` | `suites.yaml` 的命令 + 产物 + adapter |
| 判定 | 单条 `score >= threshold` | 与基线比：`regressed` / `missing` / `unproduced` / `dataset_changed` |
| 稳定性 | 同一条用例跑两次分数会变（LLM 裁判） | `kind=judge` + 绝对容差，把「方差」和「退化」分开 |
| 结果留存 | 控制台 / 可选云端 | `baselines/` `history/` 入库，CI 可复现判定 |
| 数据来源 | 写在测试文件里的 `LLMTestCase` | 各项目已有产物，由 adapter 翻译 |

一句话：**指标怎么算交给 DeepEval，算出来的分怎么被信任交给门禁。**

### 接入方式：只做翻译，不复制实现

`evalgate/providers/deepeval_provider.py` 只做三件事：把中台用例翻成 `LLMTestCase`、
调 `metric.measure(case)`、把 `score / reason` 翻回 `ProviderResult`。DeepEval 的
指标实现和 prompt 一行没改——分数必须与官方口径一致，否则「对标」就变成「另写一个裁判」。

| 中台指标名 | DeepEval 类 | 额外要求 |
|---|---|---|
| `faithfulness` | `FaithfulnessMetric` | 需要 `retrieval_context` |
| `answer_relevancy` | `AnswerRelevancyMetric` | — |
| `contextual_precision` / `contextual_recall` / `contextual_relevancy` | 同名 Metric | 需要 `retrieval_context` + `expected_output` |
| `hallucination` / `bias` / `toxicity` / `summarization` / `task_completion` | 同名 Metric | — |
| `tool_correctness` | `ToolCorrectnessMetric` | 需要 `tools_called` |
| `g_eval` | `GEval` | 必须给 `criteria`，可选 `evaluation_params` |

用例字段与 `LLMTestCase` 一一对应：`input` / `actual_output` / `expected_output` /
`retrieval_context` / `tools_called`；缺的字段传空串而不是 `None`，否则炸点会落在
DeepEval 内部而不是「你没给上下文」这种能看懂的地方。

单条裁判失败（超时、限流、内容被拒）只把这一条记 `score=null`，其余用例照常算完——
一条用例的异常不该让整批分数消失。

依赖是**惰性、可选**的：只有真正调用 `get_provider("deepeval")` 时才 import，
没装 deepeval 时其余套件、门禁和 CI 全部照常工作。

主动没接的三块：pytest 断言式集成（与本仓库「命令 + 产物」的入口形态冲突）、
DeepEval 的云端结果面板（结果要跟着仓库走，不能跟着账号走）、多轮
`ConversationalTestCase`（当前只支持单轮，多轮等有真实需求再接）。

## 已知边界

- 只支持单进程本地运行，没有并发调度与远端执行
- 没有数据库、没有 Web 服务；报告是静态 HTML
- 数据版本与质量不在本仓库范围内，`dataset_changed` 只比对产物里记录的指纹，不做数据校验
- `rag.ragas` 的消融产物没有记录实际评估条数，卡片展示的是金标集声明条数（31）
- `history` 只留主数据集指纹与指标值，没有实验配置和逐条样本；完整证据看 `baselines/` 与可重建的 `reports/`
- `ride.data_quality` 只翻译数据中台已产出的质量巡检结论，不重跑规则；分区按天滚动不算换数据集
  （版本固定 `daily`，具体分区记在 `experiment.config.partition`），失败规则与阻断数才是门禁要看的信号
- 仓库 CI 只跑 `gate --from-history` 与单元测试：兄弟仓库不在同一 checkout，
  完整回归（读真实产物）留给本地 `scripts/ci.sh`
- 裁判指标只支持单轮用例，且分数来自第三方实现；`kind=judge` 只解决「容差别太紧」，
  不消除裁判方差本身，门的松紧仍要按 `--judge-tolerance` 调
