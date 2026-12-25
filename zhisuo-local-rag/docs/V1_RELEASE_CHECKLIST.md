# 知索 v1.0 发布检查单

> 核对日期：2026-12-20。核对基线：`llizichen843-beep/my-first-rag`
> 的 `main` = `fcb9760`（Merge PR #7，知索独立成仓评估），核对时
> 无开放 PR。本文逐项记录现状：**已满足 / 未满足 / 待所有者拍板**。
> 结论先行：**现在不打 v1.0.0 标签、不发正式 Release**——真实语料
> 验证、真 CI、拆仓决定三项未闭合，版本号也仍是 0.1.0。能当场补齐
> 的小项已在本次补齐（见「本次已补齐」），其余如实标待办。
>
> 2026-12-25 补记：下文第 15 项中的 `docs/ROADMAP.md` 过期问题
> 已由 ROADMAP 现状修正关闭（阶段状态与 PR / 测试证据对齐）；
> 其余未满足 / 待拍板项与「不打 v1.0.0 标签」结论不变。下文为
> 2026-12-20 核对时的原始记录，保留不改。

## 本次已补齐（2026-12-20）

1. **隐私忽略规则自包含**：`eval/local/`、`*.private.jsonl`（及
   `*.log`）补进知索自己的 `.gitignore`，不再只依赖仓库根目录的
   规则。独立搬运后真实语料/问题集/数据库/报告仍被忽略。
   - 回归测试：`tests/test_gitignore_privacy.py`（3 个测试）断言规则存在。
   - 实测证据（合成路径，无真实资料）：在只含知索 `.gitignore` 的
     临时 git 仓库中，`git check-ignore -v` 命中
     `eval/local/questions.jsonl`、`eval/local/corpus/notes.md`、
     `eval/local/zhisuo.db`、`eval/local/report.json`
     （规则 `eval/local/`）、`secret.private.jsonl`
     （规则 `*.private.jsonl`）、`run.log`（规则 `*.log`）；
     `eval/examples/synthetic-questions.jsonl` 与 `README.md`
     未被忽略（退出码 1，正确）；`git status --porcelain
     --untracked-files=all` 不出现任何 `eval/local/` 内容。
2. **README 与实现对齐**：修正「PDF 需要额外解析层」的过期说法
   （文本型 PDF 已零依赖支持，加密/扫描型明确报错、不做 OCR，
   Office 尚不支持）；项目结构补 `pdf.py`、`eval/`、`docs/`。
3. **CHANGELOG 起步**：新增 `CHANGELOG.md`（Unreleased + 0.1.0 基线），
   发布时在此写正式条目。
4. **过期工作报告标注**：`docs/WORK_REPORT.md` 顶部加历史存档说明，
   其「9 个测试 / 不支持 PDF」是早期状态，不再代表现状。

## 逐项核对

### 已满足

| # | 项目 | 证据 |
| --- | --- | --- |
| 1 | 版本号一致性 | `pyproject.toml` 与 `zhisuo/__init__.py` 的 `__version__` 均为 `0.1.0`，无第三处版本号 |
| 2 | 全套测试（本地） | `python -m unittest discover -s tests`：60 个测试全过（本次新增 3 个隐私规则测试，此前 57 个；Python 3.12.3 实跑） |
| 3 | 仓库级检查（本地） | `python scripts/check.py` 退出码 0：教程 3 文件语法、知索 60 测试、示例评估 8 题 Recall@5 / MRR / 关键词命中均为 1.000、eval 问题集校验通过 |
| 4 | 演示与评估冒烟 | `python -m zhisuo demo` 带引用回答、置信度 high；`eval examples/eval.jsonl` 8 题全 rank=1 |
| 5 | 隐私忽略自包含 | 见「本次已补齐」第 1 项，含 `git check-ignore` 实测 |
| 6 | 许可 | 知索目录内 `LICENSE` 为 MIT，`pyproject.toml` 的 license 声明一致（仓库根目录无 LICENSE，教程代码不属此许可，拆仓后边界更清楚） |
| 7 | README 关键说法与实现一致 | 嵌入融合默认关闭、哈希向量非语义模型、改写题降分（0.875）均如实记录；Web 非法 POST 返回 JSON 400 已写入 README 并有测试；PDF 说法本次已修正 |
| 8 | 本地服务安全基线 | 默认只监听 `127.0.0.1`、请求大小限制、CSP、输出转义、LLM 密钥只读环境变量；Web 输入校验有专门测试文件 |
| 9 | 零第三方依赖 | `pyproject.toml` 无 dependencies 声明，核心只用标准库，`pip install -e .` 入口为 `zhisuo = zhisuo.cli:main` |

### 未满足

| # | 项目 | 现状与缺口 |
| --- | --- | --- |
| 10 | 真 CI | 未生效：根目录工作流在 `ci/ci.yml`（GitHub App 无 workflows 权限，写入 `.github/workflows/` 会被拒），知索自带的 `.github/workflows/ci.yml` 在子目录里 GitHub 不读取；PR 的 check runs 为 0。本地 `check.py` 等价检查通过不等于 CI 通过。另：本地只实跑 Python 3.12，CI 矩阵里的 3.10 / 3.11 未实测 |
| 11 | 真实语料验证 | 未做：只有合成示例 8 题（满分是基线，不是真实表现）。真实验证需要所有者批准语料与 20–50 个真实问题，只回传聚合指标；脚手架已就绪（`eval/`），数据未进仓、也不应进仓 |
| 12 | 语义嵌入收益 | 未验证：内置哈希向量不是语义模型，改写题开启后 Recall@5 / MRR 从 1.000 降到 0.875，默认关闭正确；真实语义 provider 的收益无数据 |
| 13 | 版本号升至 1.0.0 | 未升：仍为 0.1.0。升版应与发布决定同批做（改 `pyproject.toml` + `__init__.py` 两处并写 CHANGELOG 正式条目），不在检查单推进时抢先改 |
| 14 | 打包构建验证 | 未测：未实际构建 sdist / wheel 验证 `pyproject.toml` 打包完整性；是否上 PyPI 未定 |
| 15 | 过期文档清理 | 部分：`WORK_REPORT.md` 本次已加存档标注；`docs/ROADMAP.md` 阶段 0（9 个测试、旧分支）与阶段 1（决定最终形态）仍是旧叙述，发布前应更新或标注 |
| 16 | 备份/导出与安全清单 | ROADMAP 阶段 5 的一键导出、备份恢复、安全清单逐项复查未做；是否纳入 v1.0 范围待定（见下） |

### 待所有者拍板

| # | 决定 | 选项与影响 |
| --- | --- | --- |
| 17 | 是否独立成仓、新仓名称与可见性 | 评估结论（`docs/REPO_SPLIT_EVALUATION.md`）：建议独立、不紧急。GitHub App 不能新建仓库、不能改可见性；拆仓需所有者建仓并授权。拆仓后 README 克隆路径、CI 位置随之改写 |
| 18 | 历史保留方式（若拆仓） | 快照复制（简单，PR 历史留在旧仓）/ subtree split（保留提交历史，需所有者本地凭据）/ 不拆 |
| 19 | v1.0 的范围定义 | 是等真实语料验证 + 真 CI 都闭合再发 1.0，还是先以现状发 v0.1.0（ROADMAP 原计划）、把 1.0 留给验证之后；备份/导出、Office 支持是否进 v1 范围 |
| 20 | 发布渠道 | 只打 git 标签 + GitHub Release，还是同时上 PyPI（涉及包名占用与发布凭据） |

## 发布门槛建议（供拍板参考，非已定规则）

打 v1.0.0 标签前至少闭合：第 10 项真 CI（或所有者明确接受无 CI
发布）、第 11 项真实语料聚合指标（或明确把 v1 范围限定为合成基线
并在 Release 说明中写清）、第 13 项升版与 CHANGELOG 正式条目、
第 15 项 ROADMAP 更新。第 17–20 项决定发布形态本身，不定则不发。

## 核对方法

- 回读 `main` 提交列表（头为 `fcb9760`，与预期一致）与开放 PR（无）。
- 逐文件取回知索目录（38 个文件）与 `scripts/check.py`、教程三文件
  到本地后实跑：基线 57 测试全过、`check.py` 退出码 0；本次修改后
  60 测试全过、`check.py` 退出码 0、demo 与示例评估冒烟通过。
- 隐私规则用合成路径在临时 git 仓库做 `git check-ignore` 与
  `git status` 验证，未使用任何真实资料。
- 本次未新建仓库、未改可见性、未打标签；CI 未生效如实标注，
  不以本地检查冒充 CI 通过。
