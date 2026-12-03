# 测试用例管理与模型自动评测

这套机制将测试数据、模型配置、执行过程和评分规则分开保存，用同一批输入比较模型，并在代码或提示词变化后检查回归。现有业务测试继续验证权限、交易、重试等程序行为；新增评测记录真实模型输出和任务质量。
[按 AI 模块查看监控与指标口径](AI_MODULE_METRICS.md)。

支持需求解析、商品信息提取、求购解析、候选匹配精筛，以及图片生成商品草稿 `vision_draft`。48条合成开发用例位于 `evals/cases/`，逐例标注规则见 [用例库说明](../evals/DATASET.md)。公开商品文案与图片的导入方式见 [公开数据接入指南](PUBLIC_DATASET_INTEGRATION.md)，小样本真实调用结果见 [首轮报告](PUBLIC_DATASET_PILOT_REPORT.md)。

新增 `smart_search` 固定商品库评测：52 件商品、七类场景各 10 条基础查询、10 条改写／收紧约束查询、12 组成对关系。覆盖 MRR、MAP@5、Recall@10、零结果误杀率、解析字段统计、切片与重复一致率，见[搜索评测说明](SEARCH_EVALUATION.md)、[首轮离线结果](SEARCH_EVALUATION_REPORT.md)和[六模型三轮选型实验](MODEL_SELECTION_REPORT.md)。

公开数据的适用任务、下载核查和补标建议见 [公开数据集调研报告](PUBLIC_DATASET_REVIEW.md)。

## 题目与参考答案的来源

| 数据 | 原始输入 | 燕渡的参考答案 |
|---|---|---|
| 默认业务 48 题 | 助手构造需求解析 24 题、商品提取 8 题、求购解析 8 题、候选精筛 8 题。 | 助手同时编写预期字段、匹配判断和理由。48 题均为开发集草案。[用例说明](../evals/DATASET.md) |
| 固定搜索 80 题、52 件商品 | Codex 构造校园商品、查询及改写。80 题属于 68 个样本族。 | 运行被测程序前，助手预先列出筛选条件和相关商品 ID。商品目录和全部用例都待团队复核。[首轮报告](SEARCH_EVALUATION_REPORT.md) |
| 公开试跑 8 条文案、8 张图片 | 文案取自 TaoDescribe，图片取自 Products-10K。文案抽样只覆盖服饰、鞋和手表；8 张图片均为可辨认的单件商品。 | Codex 根据原文和图片预标燕渡业务字段。文案试跑只核对类别和价格应为空，图片 8 张有 6 张与预标类别一致。[抽样与逐例结果](PUBLIC_DATASET_PILOT_REPORT.md) |
| 搜索专项 | 11 月 21 日的笔记本歧义专项扩展原商品库。另一次实验由同一助手新编 18 件商品和 28 条查询，含 12 种有货意图各两种说法、4 条无货查询。 | 专项答案按实验目的预先编写，后者也未独立复核。分析表现时须注明使用的商品库和查询版本。[笔记本专项](../evals/experiments/2026-11-21-local-embeddings/README.md) · [新商品专项](../evals/experiments/2026-11-21-server-embeddings/README.md) |

11 月 15 日横评中的 136 道题由上述 48 道业务题、80 道搜索题和 8 道公开文案组成。七组远程配置各跑三轮，得到 2,856 次远程请求。重复轮次能观察同一输入的输出波动，独立题目的数量仍是 136。图片另行评测。[运行记录](MODEL_SELECTION_REPORT.md)

### 哪些结论需要额外的数据

- **预算标注存在版本冲突。** 对“两百多买鼠标”，[默认 v1](../evals/search_benchmark/cases/search-price-01.json)把 40 元和 50 元商品也列为相关；[后续实验](../evals/experiments/2026-11-21-reproduction/source/evals/search_benchmark/cases/search-price-01.json)按已约定的 200–300 元区间，只接受固定库中 220、260、300 元的商品。历史结果按各自标注解读。评估现行预算规则时，应让候选版本在同一套新区间标注上重跑。
- **偏好顺序有漏测。** 对[“最好带车锁”](../evals/search_benchmark/cases/search-preference-01.json)，普通车和带锁车都满足硬条件。解析正确且两件都返回时，交换两车的位置，默认评分的整例通过、MRR、AP@5、Recall@10 均相同。检验偏好排序应另外核对带锁车排在普通车之前。[默认评分](../evals/search_eval.py) · [已有专项检查](SMART_SEARCH_REGRESSION_20261121.md)
- **开发集分数不能估计真实用户命中率。** 11 月 21 日的实验中，同一版本的本地规则在反复调过的有货查询上首位命中 74/74，在新商品、新问法上为 8/24。两批题的商品与措辞同时变化，无法单独归因。正式比较可请未参与调参的同学独立写查询，对冻结商品库分别标记全部合格商品和更符合偏好的商品，再按意图整组留出。这样即使暂不使用线上数据，也能验证新场景。[逐项对照](../evals/experiments/2026-11-21-server-embeddings/README.md)

## 文件与职责

| 位置 | 职责 |
| --- | --- |
| `evals/cases/<任务>/<ID>.json` | 输入、预期、标签、启用状态、数据划分和判定理由 |
| `evals/schema.py` | 校验输入、业务枚举、ID、同义词及跨集合测试族 |
| `evals/models.json` | 模型配置；密钥只保存环境变量名 |
| `evals/adapters.py` | 复用业务函数、当前提示词、输出校验和回退行为 |
| `evals/providers.py` | 真实接口调用、重试、原始响应、耗时与usage记录 |
| `evals/scoring.py` | 确定性的字段、集合、候选结论和引用来源评分 |
| `evals/selection_policy.json` | 选型门槛、规则状态与最少样本量 |
| `evals/reporting.py` | 汇总、选型理由、失败清单、回归比较 |
| `scripts/run_model_eval.py` | `validate`、`list`、`run`、`compare` 命令 |
| `evals/baselines/local-rules-v1.2/` | 评分器 1.2 的本地规则回归基线；旧版基线保留在原目录 |
| `evals/search_benchmark/` | 固定商品库、80 条搜索用例、12 组蜕变关系 |
| `evals/baselines/search-v1.2/` | 搜索 local / oracle 各重复三次的回归基线 |

## 本地执行

在项目根目录，使用安装了 `backend/requirements.lock.txt` 的 Python 3.12 环境：

```powershell
python scripts/run_model_eval.py validate
python scripts/run_model_eval.py list --tasks intent_parse
python scripts/run_model_eval.py run --models local-rules --output test-results/model-eval
python scripts/run_model_eval.py compare --baseline evals/baselines/local-rules-v1.2 --current test-results/model-eval --output test-results/model-regression --fail-on-regression
```

Windows也可将 `python` 替换为 `.\.venv\Scripts\python.exe`。每次运行使用新的空目录；省略 `--output` 时自动生成 `evals/results/<UTC时间及随机ID>/`，该目录不进入Git。

支持 `--tasks`、`--tags`、`--case-ids`，多个值用逗号分隔；多个标签按“任意标签命中”筛选。默认运行启用的开发集，使用 `--split holdout` 单独执行保留集。`--repeats` 设置每例重复次数；`--seed` 固定调度顺序，按用例交错运行各模型。

`--concurrency` 默认为 1，允许 1–8 个独立工作进程。每个进程隔离业务函数替换和搜索数据库；每条结果完成后立即写入记录。并发数随 manifest 冻结，不同并发数的运行拒绝直接回归比较。并发实验的 P95 表示该负载下的客户端等待时间，不能直接解释为单请求延迟；进程调度和建库耗时不计入模型／搜索服务计时。

```powershell
python scripts/run_model_eval.py run --models local-rules --case-ids intent-014,intent-021 --output test-results/negation-check
```

`run` 正常完成诊断时退出0，即使有未通过用例；`--require-pass` 会在任何用例未通过时退出1。配置错误、空筛选结果或不可比较的回归退出2，中断退出130。自动回归通过 `compare --fail-on-regression` 检查新增退化，保留基线中已知的失败场景。

## 增删用例

新增时复制同任务JSON，分配唯一ID，修改输入、预期与理由，然后运行 `validate`。停用时设 `enabled: false` 并在 `rationale` 写明原因；删除由Git历史追溯。用例的标准答案独立于某个模型的输出。

`expected.fields` 中省略字段表示不评价，`null` 表示明确期望为空。`expected.sets` 的每个内层列表是一个概念的合法同义表达，完整词项匹配，缺项和额外项都会扣分。修改评分逻辑时递增 `evals/__init__.py` 中的 `SCORER_VERSION`，原结果不再作为同口径回归基线。

同一测试族及同源素材整组划分到dev或holdout。开发集用于修改提示词，保留集应独立构造、人工复核。当前48例全部为 `dev/draft`，需团队复核后再作为正式评测资料；已经用于调试的样例不能仅修改split就当作独立保留集。

## 真实模型比较

`text-a`、`text-b` 是待配置的候选槽位。由执行环境注入以下变量：

| 配置 | 候选A | 候选B |
| --- | --- | --- |
| 服务商精确模型ID | `EVAL_MODEL_A` | `EVAL_MODEL_B` |
| API基础地址，包含服务商要求的版本路径 | `EVAL_BASE_URL_A` | `EVAL_BASE_URL_B` |
| API密钥 | `EVAL_API_KEY_A` | `EVAL_API_KEY_B` |

客户端在基础地址后追加 `/chat/completions`，要求HTTPS和JSON对象输出。评测不读取应用 `.env`，不构造生产数据库、邮件或图片服务配置。它复用 `services.parse_intent/parse_item/parse_wanted` 与 `buyer_agent.review_candidates`，在独立顺序执行进程中替换模型调用边界，获取当前提示词并观测响应；没有复制另一套业务prompt。

```powershell
python scripts/run_model_eval.py run --models text-a,text-b --tasks intent_parse --repeats 3 --max-requests 300 --allow-remote --output test-results/text-comparison
```

当前24条需求例、两个模型、三次重复、每次最多一次重试，最坏为288次请求。执行前检查最坏请求数，超过上限整轮拒绝启动。请求上限控制次数，不等于人民币预算；实际费用由模型计价和token用量决定。

默认温度0.1，解析输出上限2500 tokens，精筛5000 tokens；配置可覆盖 `max_tokens`、`thinking`、`timeout`、`retries`。只对网络错误、超时、429和5xx重试；无效JSON、截断和schema错误直接记失败。报告保留每次尝试，最终延迟包含退避与重试。

可在配置中增加 `pricing`：`input_per_million_cny`、`output_per_million_cny`、可选 `cached_input_per_million_cny`，并填写价格来源 `source` 与核对日期 `checked_at`。仅在计价及usage齐全时计算费用。重试中任一请求计费未知，整次总费用仍为未知；已知部分可查看逐次记录。

## 评分与失败归属

| 任务 | 自动指标 | 仍需人工复核 |
| --- | --- | --- |
| 需求／求购解析 | 整例通过率、字段与条件集合断言、格式合法率、澄清触发 | 澄清是否准确指出问题、合法同义词是否完整 |
| 商品提取 | 分类、价格、校区、成色、标签的声明断言 | 标题与描述的事实保留；未给字段是否被臆测 |
| 候选精筛 | 三分类macro-F1、错误推荐率、候选完整性、引用来源 | 引用是否逻辑上支持结论 |

整例通过要求该例全部已声明断言通过；平均评分是每例断言得分的平均，不能写成课程要求的“字段准确率”。macro-F1固定平均三类，缺样本的类别记0；错误推荐率分母为预期非MATCH的候选。

报告同时保存 `raw_output`、`output`、`raw_score`、`score`、`application_score` 和 `fallback_used`。商品／求购接口在模型失败后可能返回本地规则结果：模型评分仍为0，应用结果另列。精筛将缺少证据的MATCH降为UNCERTAIN时，保留修改前后的判断。求购模型原始输出是ParsedIntent，`raw_score`先按生产映射转为求购字段，再和求购答案比较；原始对象仍保留。

失败请求留在分母。精筛失败时所有预期候选保留为INVALID预测，不能把失败批次从macro-F1中删除。本地规则的运行耗时不参与远程模型网络延迟的比较。

## 输出与回归

每轮输出包含：

- `manifest.json`：代码SHA、未提交状态、实现哈希、测试集哈希、评分器版本、模型配置、重复次数、运行完整性。
- `cases.json`、`policy.json`：当次输入和评分目标、选型规则快照。
- `records.jsonl`：逐例输入对应ID、原始输出、校验后结果、错误、token、费用和各次尝试。
- `summary.json`、`summary.csv`、`report.md`：分任务汇总、失败清单和选型结论。

Ctrl+C保留已完成结果，并将运行标记为不完整。回归要求模型配置、评分器版本、重复次数一致，只比较共有且未修改的用例；新增、删除和修改单列。通过转失败或已有失败的评分下降都会使回归命令退出1。没有共有用例、缺失记录或不完整运行时拒绝比较。

替换基线前先检查失败变化、标签修改和评分器版本。基线不因当前结果变差而自动更新。`cases.json`快照、逐例记录和manifest应一并保留。

## 选型规则

`selection_policy.json` 默认 `status: draft`。团队在实测前确定门槛后改为 `confirmed` 或 `locked`。正式建议要求：人工复核的保留集、每任务至少20例、完整重复运行、至少两个不同远程候选、相同用例与可核对的结果。

先检查任务质量和错误率门槛，再按整例通过率形成质量候选组；`quality_tolerance` 默认为0，只有通过率相同才进入同档。质量同档且费用都已知时比较费用，否则使用P95延迟并注明费用未参与。解析与精筛分别选型。候选全部未达标时报告具体原因；本地或开发集诊断保留“尚未确定优选模型”。首版规则中的20例、精筛F1和错误率门槛均为项目拟定值，可在实验前调整并冻结。

## CI执行

现有 `Application checks` 在Windows和Linux上运行业务测试、评测框架测试、用例校验、本地规则评测与基线比较，并上传报告。离线CI不需要密钥。

新增 `Model evaluation` 使用 `workflow_dispatch` 手动触发。仓库Variables配置 `EVAL_MODEL_A/B`、`EVAL_BASE_URL_A/B`，Secrets配置 `EVAL_API_KEY_A/B`；可选择模型、集合、重复次数及请求上限。所有输入先传入环境变量再作为带引号的命令参数，结果作为Actions artifact保留30天。

首轮诊断与选型依据见 [模型选型报告](MODEL_SELECTION_REPORT.md)。
