# Changelog

知索 Zhisuo 的版本记录。格式参考 Keep a Changelog，版本号遵循语义化版本。
当前版本 0.1.0；v1.0.0 的发布门槛见 `docs/V1_RELEASE_CHECKLIST.md`，
未闭合前不打正式发布标签。

## [Unreleased]

- 备份/导出与恢复（v1 补功能，ROADMAP 阶段 5）：`zhisuo backup
  <目录>` 用 SQLite 在线备份 API 生成一致性副本 + `manifest.json`
  （sha256、文档/片段计数、版本）；`zhisuo restore <目录>` 先校验
  清单与校验和，目标已存在时拒绝覆盖（`--force` 才覆盖）。
  新增 `tests/test_backup.py`（6 测试），全套 101 测试。
- 公开语料验证（2026-12-27）：中文维基百科 24 条目 / 230 片段，
  28 道有答案题 Recall@5 ≈ 0.929，无答案探针 2/2 正确拒答；
  失败分类与边界见 `docs/PUBLIC_CORPUS_VALIDATION.md`。公开语料
  不替代个人真实语料验证。

- `docs/ROADMAP.md` 按现状逐项修正（2026-12-25 核对 `main`
  `9ba52b0`）：阶段 0–5 状态与 PR / 测试证据对齐，未完成项与
  待所有者拍板项（拆仓、真实语料、发布渠道）如实保留；根 README
  实验记录份数、知索 README 流程图的 PDF 格式同步小修。

- 隐私忽略规则自包含：`eval/local/`、`*.private.jsonl`、`*.log` 补进
  知索自己的 `.gitignore`，独立搬运后仍保护本地真实语料/问题集/报告；
  新增 `tests/test_gitignore_privacy.py` 回归测试。
- README 修正 PDF 支持的过期说法，项目结构补 `pdf.py` / `eval/` / `docs/`。
- 新增 v1.0 发布检查单 `docs/V1_RELEASE_CHECKLIST.md`，逐项核对现状。
- `docs/WORK_REPORT.md` 加历史存档标注（早期 9 测试 / 无 PDF 状态）。

此前已合并、尚未随正式版本发布的变更：

- 可选嵌入融合第三路检索（provider 注入 + RRF）；内置哈希特征向量
  非语义模型、默认关闭，改写题实测降分已如实记录在 README。
- Web 界面 POST 输入校验：非法请求返回 JSON 错误与 400，不再断连接。
- 真实语料验证脚手架 `eval/`：问题集格式、校验工具、本地一键评估，
  真实数据只放 `eval/local/` 不进仓库。
- 独立成仓评估 `docs/REPO_SPLIT_EVALUATION.md`：建议独立、不紧急。
- 零依赖文本型 PDF 提取（加密/扫描型明确报错，不做 OCR）。

## [0.1.0]

- 首个基线版本：零第三方依赖的本地中文知识库问答引擎。
- 增量索引（SQLite、哈希去重）、标题感知分块与行号溯源、中文单字 +
  双字词组分词、BM25 + TF-IDF 双路检索、RRF 融合、MMR 去重。
- 抽取式引用回答与证据不足拒答；可选 OpenAI 兼容 LLM 改写
  （密钥只读环境变量，失败回退抽取式）。
- CLI（index / ask / search / stats / eval / serve / demo）与本地
  Web 界面；示例知识库与 8 题评估集（Recall@5 / MRR 基线 1.000，
  小样本，仅作基线）。
