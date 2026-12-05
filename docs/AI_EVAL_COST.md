# 评测调用与费用

先用 `dry-run` 看计划，再决定是否发请求。报告把费用算到每一次实际尝试，能分别查看每个模型、每个模块和每道题的用量。金额按接口返回的 token 和对应单价估算，最终扣款以平台账单为准。

## 运行前看请求数

在 `backend` 目录运行。下面只检查本地数据和配置，不会调用模型。

```bash
python -m eval.cli dry-run --node 2.4 --split all --candidate text-primary --attempts 1
```

这条命令计划对一个候选模型评测 30 题。在 `--attempts 1` 下，文本最多发 30 次请求。要比较两个模型，再加一个 `--candidate text-alt`。省略 `--candidate` 时默认选择配置中适用于这些模块的所有候选。其他模型可以放在自己的配置文件中，通过 `--config` 指定。

| 计划字段 | 含义 |
|---|---|
| `estimated_model_calls` | 所选模型都已配置时，按每题一次计算的请求数。 |
| `max_model_calls` | 考虑所有重试的请求上限。文本按题数 × 候选数 × `--attempts`，视觉还要乘 2，视觉接口遇 429 或 5xx 可内部重试一次。 |
| `available_model_calls` 和 `available_max_model_calls` | 只统计已提供模型名、地址和密钥的候选。这一步不验证凭据能否使用。 |
| `plan` | 分候选、分模块的明细。2.3 在本地运行，模型调用数为零。 |

需要预估金额时，同时传 `--expected-input-tokens` 和 `--expected-output-tokens`，两者均为**每次请求**的假设用量。可以参考同一模型、同一模块上一次的记录。输出的 `*_no_retries` 和 `*_all_retries` 分别表示一次成功、每次都触发重试的情形。实际输入、输出、图片、缓存和时段可能不同，金额不构成消费上限。没有对应价格时金额留空。

```bash
python -m eval.cli dry-run --node 2.4 --split all --candidate text-primary --attempts 1 \
  --expected-input-tokens 800 --expected-output-tokens 200
```

确认要发请求时可设置 `--max-calls`。若请求上限超过指定值，命令在第一笔调用前退出，不生成新报告。`dry-run` 按所有选中候选检查，`run` 按配置完整的候选检查。默认每题最多尝试 3 次。以下示例会产生真实调用，目录名可按运行日期更换。

```bash
python -m eval.cli run --real --node 2.4 --split all --candidate text-primary \
  --attempts 1 --max-calls 30 --out ../reports/eval/review-repeat
```

次数上限只覆盖这一次 `eval.cli run`，不包括另行执行的 `check-models`、其他进程、外层启动脚本的预检或平台内部的处理。用 `run --offline --node 2.3` 测实际本地检索，用 `run --fixture` 检查评测脚本。两者都可以传 `--max-calls 0`。fixture 的模拟答案不能用于比较模型质量。

## 价格从哪里来

[七牛单价快照](../backend/eval/prices.qiniu.json)记录了六个型号的单价、计价单位、核对日期和官方来源。五模型对比使用 Qwen 3.8 Flash 的完整 ID `qwen/qwen3.8-flash-next`。3.7 的价格保留用于历史核算。[计价代码](../backend/eval/qiniu_pricing.py)逐次考虑模型、输入长度、缓存命中和创建、请求发起时间。带时区的时间转换为北京时间。缺少时间或缓存信息时，报告保留仍可能适用的价格范围和所用假设。例如未报告缓存命中数时，点估计按零命中，范围还考虑可能命中的输入。峰时核算未逐日核对法定节假日。单价快照只自动用于七牛网关，其他域名可以在候选配置里明确指定 `provider` 为 `qiniu`。不在快照里的模型不会借用相近型号的价格。

对其他网关，可在 [候选配置](../backend/eval/models.json)对应条目填写 `price_per_1k_input`、`price_per_1k_output` 和 `currency`，两项单价均按每千 token 填写。可选的 `price_model` 绑定具体模型 ID，`price_source` 和 `price_as_of` 记录来源及日期。建议每次换模型或网关时检查绑定。手填单价优先，对全部输入、输出统一计价，不区分缓存和时段。如果通过环境变量覆盖固定模型 ID，原型号的手填价格不自动套到新型号。没有核实的价格留作 `null`。不同币种不相加。

## 运行后看哪些字段

`summary.md` 按模型和模块汇总，`results.json` 中的 `usage_by_candidate` 汇总同个候选的各个模块，`runs[].usage` 是单个模块的用量。`samples[].events` 保留每次 HTTP 尝试的发起时间、模型、HTTP 状态（如有）、用量、估价、来源和假设。观察回调只记录允许的用量字段，不收集响应正文、密钥或请求头。

| 字段 | 如何解读 |
|---|---|
| `calls`、`failed_calls`、`retry_calls` | 每次 HTTP 尝试计一次。连接失败、HTTP 错误、无效响应仍计入。重试可能成功也可能失败，这三列不相加。 |
| `calls_in_failed_attempts`、`failures` | 前者统计结果未能通过处理的外层尝试涉及的请求数，后者统计最终失败的题数。重试成功的题目可能有失败请求。 |
| `input_tokens`、`output_tokens` | 分别要求每次请求都报告对应字段。缺失时返回 `null`，已知部分另计入 `known_input_tokens`、`known_output_tokens`。接口明确返回的 0 仍计作有效用量。 |
| `usage_coverage`、`price_coverage` | 分母均为实际尝试次数。分子分别是输入输出计数都完整的次数、可以给出金额点估计的次数。没有外部请求时覆盖率无定义。 |
| `estimated_cost`、`known_cost` | 总额要求每次请求都能估价，失败请求有用量时也计入。部分请求无法估价时总额为 `null`，可估部分计入 `known_cost`。完全没有外部请求时金额为 0。 |
| `cost_min`、`cost_max` | 在已报告用量和所列计价假设下的情景范围。若有请求缺少用量或无法确定价格范围，这两列不能描述整轮费用。 |
| `cost_per_correct_sample` | 模块总估价除以通过 `eval.cli cases` 同一逐题规则的题数。分子包含错题和重试。没有正确题或总估价缺失时留空。比较时还需核对数据版本、模块和判分规则。 |

旧报告保留原样。旧观察记录可能漏掉视觉重试，也可能对无效输出重复记录事件。用旧报告重算时应注明可核对的范围、对应的价格快照及缺失情况。离线改分不会产生新的模型费用。

## 如何比较耗时

`runs[].timing` 按模块汇总，`timing_by_candidate` 合并该候选的全部记录。每项有有效观测数、平均值、P50、P95 和累计值。分位数按从小到大排序后的位置 `(n − 1) × p` 线性插值，包含失败的题和请求。合并时从逐题观测重算。没有相应计时的记录不计入该项分布，查看 `count` 可判断覆盖情况。

| 字段 | 起止点 |
|---|---|
| `latency_ms` | 处理单道题开始至返回答案或失败。包含本地处理、每次请求、重试及等待。 |
| `http_elapsed_ms` | 在客户端发起一次 HTTP 请求至收到完整响应或传输失败。包含网络和网关等待，无法分离模型在服务器上的推理时间。 |
| `elapsed_ms` | 上述请求及其响应解析、基础校验的耗时。历史观察器的起止位置可能不同，比较时请核对版本。 |

并发请求的累计耗时不能当作整批实际等待时间。不同网关、并发数、缓存命中、推理参数和输出长度都会影响观测。比较模型时应尽量用同一组题并写明运行条件。计时随时段变化，单次运行只能说明当时的表现。
