# 知索真实语料验证脚手架

目的：在**自己的真实资料**上验证知索的检索质量（Recall@k / MRR / 关键词命中），
同时保证真实语料、真实问题和评估报告**永远不进仓库**。

仓库里只有：格式规范、校验工具、运行脚本、模板和**合成示例**。
真实数据一律放在 `eval/local/`（已被 `.gitignore` 忽略）或仓库外目录。

## 文件一览

| 文件 | 作用 |
| --- | --- |
| `README.md`（本文件） | 格式规范 + 本地验证流程 |
| `questions.schema.json` | 单条问题的 JSON Schema（编辑器可据此提示） |
| `questions.template.jsonl` | 问题集模板，复制到 `eval/local/` 后改 |
| `examples/synthetic-questions.jsonl` | 合成示例（对应 `examples/knowledge` 示例知识库） |
| `validate_questions.py` | 问题集校验工具（零第三方依赖） |
| `run_local_eval.py` | 一键本地流程：校验 → 索引语料 → 评估 → 写报告 |
| `local/`（不进仓库） | 真实语料、真实问题集、数据库、报告放这里 |

## 问题集格式（JSONL）

每行一个 JSON 对象；空行和以 `#` 开头的注释行会被跳过
（与 `zhisuo.evaluate.load_cases` 一致）。

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| `id` | 是 | 全集唯一，建议 `类别-序号`，如 `physics-001`；只允许字母、数字、`.`、`_`、`-` |
| `question` | 是 | 你会真实问的问题，非空字符串；全集不得重复 |
| `expected_sources` | 是 | 期望命中的来源文件名或相对路径（非空列表，子串匹配）；不得写绝对路径或 `..` |
| `expected_keywords` | 否 | 期望在检索结果中出现的关键词（非空列表） |
| `category` | 否 | 类别，如学科/主题，便于分组看短板 |
| `difficulty` | 否 | `easy` / `medium` / `hard` |
| `tags` | 否 | 标签列表 |
| `notes` | 否 | 备注：为什么问这题、期望答案要点 |

未知字段会报错——这是故意的，避免字段名拼错后被静默忽略、
指标算出来却不知道为什么不对。

示例（合成）：

```json
{"id": "syn-001", "question": "什么是 RAG？它为什么能减少幻觉？", "expected_sources": ["rag.md"], "expected_keywords": ["检索增强生成", "幻觉"], "category": "合成示例", "difficulty": "easy"}
```

旧格式 `examples/eval.jsonl` 没有 `id`，校验时加 `--allow-missing-id`。

## 隐私边界（重要）

- 真实语料、真实问题、数据库（`*.db`）、报告只放 `eval/local/` 或仓库外，
  `.gitignore` 已忽略 `eval/local/` 与 `*.private.jsonl`。
- 校验工具默认拦截疑似个人敏感信息（邮箱、手机号、身份证号样式、
  API 密钥样式、长数字串），防止误提交。确需在本地问题里保留时，
  加 `--allow-suspected-personal-data`——**不要**对将要提交的文件用这个开关。
- 报告里含问题原文和命中的来源文件名，同样不要提交真实语料的报告。
- 分享结论时只分享聚合指标（题数、Recall@k、MRR）和脱敏后的失败类型。

## 本地验证流程

在 `zhisuo-local-rag/` 目录下执行。

### 1. 准备真实语料与问题集（本地）

```bash
mkdir -p eval/local/corpus
# 把你的资料复制/链接到 eval/local/corpus/（或直接用仓库外的目录）
cp eval/questions.template.jsonl eval/local/questions.jsonl
# 编辑 eval/local/questions.jsonl：写 20~50 个真实问题，
# expected_sources 填你预期答案所在的资料文件名。
```

出题建议：覆盖不同类别与难度；包含「答案在某一份资料里」的定位题、
需要跨段落的综合题、以及资料里没有答案的问题（看系统是否乱答，
这类题的 `expected_sources` 填最接近的资料并在 `notes` 注明「应拒答」）。

### 2. 校验问题集

```bash
python eval/validate_questions.py eval/local/questions.jsonl --min-cases 20
```

### 3. 一键索引 + 评估

```bash
python eval/run_local_eval.py \
    --corpus eval/local/corpus \
    --questions eval/local/questions.jsonl \
    --db eval/local/zhisuo.db \
    --report eval/local/report.json
```

输出问题数、Recall@5、MRR、关键词命中率，并逐题列出未命中的问题；
完整明细在 `eval/local/report.json`。语料或问题集不在 `eval/local/`
也不在仓库外时，脚本会警告误提交风险。

也可以分步用知索 CLI：

```bash
python -m zhisuo index eval/local/corpus --db eval/local/zhisuo.db
python -m zhisuo eval eval/local/questions.jsonl --db eval/local/zhisuo.db --json
```

### 4. 看报告、迭代

- 未命中题先分清是**问题集写错**（期望来源填错）、**语料没索引到**
  （格式不支持/文件损坏），还是**检索真的没找对**（分块、切词、排序问题）。
- 改了检索逻辑后，用同一问题集重跑，对比 Recall@k / MRR 是否回退；
  问题集只增不改旧题，指标才可比。
- 基线参考：仓库合成示例应保持满分（`scripts/check.py` 已校验）；
  真实语料没有统一及格线，看趋势和失败类型比看单次数字重要。

## 合成示例冒烟（无需真实资料）

```bash
python eval/validate_questions.py eval/examples/synthetic-questions.jsonl
python eval/run_local_eval.py \
    --corpus examples/knowledge \
    --questions eval/examples/synthetic-questions.jsonl \
    --db /tmp/zhisuo-smoke.db --report /tmp/zhisuo-smoke-report.json
```

仓库根目录的 `python scripts/check.py` 也会校验合成示例与模板，
并跑知索全部单元测试（含本脚手架的校验器测试）。
