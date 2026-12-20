# 知索独立成仓评估

> 评估基线：`llizichen843-beep/my-first-rag` 的 `main` = `e17b2c6`
> （Merge PR #6，2026-12-20）。评估时无开放 PR、无开放 Issue。
> 本文只做评估与迁移清单，**不新建仓库、不移动任何文件**。当前 GitHub App
> 也不能新建仓库；真正拆分需要仓库所有者先建仓并授权（见「前置条件」）。
> 文中文件数/字节数为基线时点数，不含本文自身；本文落地后知索侧为 38 个文件。

## 结论先行

**建议独立成仓，但不紧急；时机由所有者决定，不由技术阻塞决定。**

- 技术上已经可拆：知索是一个自带 `pyproject.toml`、`LICENSE`、README、
  测试、示例与评估脚手架的完整子项目，零第三方依赖；与教程代码之间
  **没有任何代码级互相引用**（见「依赖关系」）。拆分是文件搬运加少量
  文档/配置改写，不是代码重构。
- 继续同仓的代价正在累积：最近 6 个 PR 里 5 个是知索的（#1、#3、#4、
  #5、#6，只有 #2 是仓库级 CI）；根 README 已被迫加入「知索 PDF 支持」
  「知索嵌入融合」两节产品文档，与教程定位混杂；知索自带的
  `.github/workflows/ci.yml` 埋在子目录里，GitHub 根本不会读取，
  等于没有 CI；知索 README 的快速开始要先克隆教程仓库再 `cd` 进子目录。
- 拆分的真实风险不在代码，而在三件小事：真实语料的 `.gitignore`
  隐私规则目前只在根目录、子目录自带的那份没有（见风险 1）；
  新仓根目录的 `.github/workflows/` 写入可能被 GitHub App 权限拒绝
  （见风险 2）；历史记录（PR、blame）默认不会跟过去（见风险 3）。
  三件都有明确对策，但都需要所有者参与或拍板。
- 推荐时机：**在下一次对外分享、发布 v0.1.0、或开始真实语料验证
  （ROADMAP 阶段 2）之前完成**，以先到者为准。若近期只是继续内部
  迭代功能，同仓再放几个 PR 也没有技术损失；但每多一个知索 PR，
  将来要交代的历史就多一段。

## 现状盘点（基线 e17b2c6）

全仓 55 个文件，约 326 KB，分成两个互不依赖的部分：

| 部分 | 文件数 | 字节数 | 定位 |
| --- | ---: | ---: | --- |
| `zhisuo-local-rag/`（知索） | 37 | 180,305 | 产品线：零依赖中文知识库问答引擎 |
| 其余（教程） | 18 | 145,449 | 学习记录：LlamaIndex + Ollama 教程复现与三次检索实验 |

历史：`main` 共 16 个提交。教程部分是最初 3 个提交；此后除仓库级
CI（PR #2）外，全部提交都是知索的。知索的迭代节奏已经完全主导本仓。

本地验证（评估时实跑）：`python scripts/check.py` 全部通过——教程
3 个文件语法检查、知索 57 个单元测试、示例评估 8 题
Recall@5 / MRR / 关键词命中均为 1.000、eval 问题集校验通过。

## 拆分清单

### 迁出到新仓（知索，37 个文件，整体上移一层）

`zhisuo-local-rag/` 的全部内容成为新仓根目录，内部相对结构不变：

- 包代码 `zhisuo/`（13 个文件）：`__init__.py`、`__main__.py`、
  `answer.py`、`chunking.py`、`cli.py`、`embedding.py`、`engine.py`、
  `evaluate.py`、`pdf.py`、`retrieval.py`、`store.py`、`tokenizer.py`、
  `web.py`
- 测试 `tests/`（5 个文件）：`test_zhisuo.py`、`test_pdf.py`、
  `test_embedding.py`、`test_eval_questions.py`、`test_web_validation.py`
- 评估脚手架 `eval/`（6 个文件）：`README.md`、`run_local_eval.py`、
  `validate_questions.py`、`questions.schema.json`、
  `questions.template.jsonl`、`examples/synthetic-questions.jsonl`
- 示例 `examples/`（5 个文件）：`eval.jsonl` 与
  `knowledge/{rag,retrieval,study,finance}.md`
- 文档 `docs/`（3 个文件，本文落地后 4 个）：`ARCHITECTURE.md`、
  `ROADMAP.md`、`WORK_REPORT.md`、本文
- 根文件（5 个）：`README.md`、`pyproject.toml`、`LICENSE`（MIT）、
  `.gitignore`、`.github/workflows/ci.yml`

迁出时必须同步改写（不是原样搬运）：

| 文件 | 改写内容 |
| --- | --- |
| `.gitignore` | **补上 `eval/local/` 与 `*.private.jsonl`**（见风险 1）；可顺带补 `*.log` |
| `README.md` | 快速开始的克隆地址改为新仓、去掉 `cd my-first-rag/zhisuo-local-rag`；顺手修正「已知局限」里「PDF 需要额外解析层」的过期说法（PDF 已在 PR #4 落地） |
| `.github/workflows/ci.yml` | 位置从子目录变成新仓根目录，内容无需改；但写入可能受权限限制（见风险 2） |
| `docs/ROADMAP.md` | 阶段 1「决定最终形态」关闭并记录决定；阶段 0 的旧分支/提交记录保留作历史或标注出处 |
| `docs/WORK_REPORT.md` | 内容已过期（写的是 9 个测试、无 PDF）；归档标注日期，或更新后保留 |
| `pyproject.toml` | 内容无需改（包名、入口、readme 都是相对路径）；发布 v0.1.0 时再动版本号 |

### 留在 my-first-rag（教程，18 个文件）

- 教程代码：`workflow.py`、`workflow.ipynb`、`run_rag.py`、
  `rag_tfidf.py`、`evaluation.ipynb`
- 实验数据与记录：`data/.gitkeep`、`eval-data/test.csv`、
  `eval-data/paul_graham/paul_graham_essay.txt`、`docs/` 下 4 篇中文记录
  （走读、检索段数对照、TF-IDF 与向量检索对照、大模型是否改善中文回答）
- 仓库文件：`README.md`、`.gitignore`、`requirements.txt`、
  `ci/README.md`、`ci/ci.yml`、`scripts/check.py`

留仓侧必须同步改写：

| 文件 | 改写内容 |
| --- | --- |
| `README.md` | 删除「知索 PDF 支持」「知索嵌入融合」两节，换成一段指向新仓的链接与一句话说明；「本地检查与 CI」一节同步更新 |
| `scripts/check.py` | 删除知索测试/评估/eval 校验三部分，只留教程语法检查；或保留脚本但明确只查教程 |
| `ci/ci.yml`、`ci/README.md` | 描述改为只跑教程语法检查；注意此后 CI 的实际覆盖会变薄（教程代码依赖 Ollama 无法在 CI 真跑） |
| `.gitignore` | 删除 `zhisuo-local-rag/eval/local/` 一行（路径已不存在）；`*.private.jsonl` 可保留作通用防护 |

### 不迁也不留：需要所有者拍板的两件

- 新仓名称与可见性（公开/私有）。ROADMAP 阶段 1 早已把这列为
  「需要所有者决定」，至今未定；这是拆分的第一道门。
- 历史保留方式（见风险 3 的三种方案）。

## 依赖关系

代码级依赖为零，这是本次评估最关键的事实，逐项核对如下：

- **知索 → 教程：无。** `zhisuo-local-rag/` 内全部 Python 文件的
  import 只有标准库与包内相对导入；不引用 `workflow.py`、
  `rag_tfidf.py`、`eval-data/` 或根目录任何文件。`pyproject.toml`
  无第三方依赖声明，`pip install -e .` 在子目录内即可独立工作。
- **教程 → 知索：无。** `workflow.py`、`run_rag.py`、`rag_tfidf.py`
  只依赖 `requirements.txt` 里的 LlamaIndex / Ollama / sentence-
  transformers 等，与知索无关。
- **数据依赖：无。** 知索示例知识库与评估集都在 `examples/`、`eval/`
  内自带；教程的 `data/`、`eval-data/` 不被知索读取。
- **唯一的耦合是仓库级编排与文档**，共四处，全部在上表改写清单内：
  1. `scripts/check.py` 用子进程串起教程语法检查与知索测试/评估；
  2. 根 `README.md` 的知索两节与检查说明；
  3. 根 `.gitignore` 的知索真实语料隐私规则（`zhisuo-local-rag/eval/local/`、
     `*.private.jsonl`）；
  4. `ci/README.md` / `ci/ci.yml` 对检查范围的描述。
  反方向只有文字引用：知索 README 的克隆路径、ROADMAP 与
  WORK_REPORT 里对 `my-first-rag` 的历史叙述。

## CI / 文档 / 引用影响

- **CI 现状是「两边都没有真 CI」。** 根目录工作流放在 `ci/ci.yml`
  而非 `.github/workflows/`（GitHub App 无 workflows 权限，2026-12-13
  实测写入被 403 拒绝，见 `ci/README.md`）；知索的
  `zhisuo-local-rag/.github/workflows/ci.yml` 在子目录里，GitHub
  只读仓库根目录的 `.github/workflows/`，同样不生效。所以拆分
  **不会弄坏任何正在运行的 CI**，check runs 现在就是 0。
- **拆分后 CI 的机会与门槛：** 知索的 ci.yml 内容本身是好的
  （Python 3.10/3.11/3.12、编译检查、57 个测试、demo 与评估冒烟），
  只要落到新仓根目录 `.github/workflows/ci.yml` 就能真跑——但这一步
  写入大概率仍被 App 权限拒绝，需要所有者在网页上手动复制，或给
  App 授予 workflows 权限。教程仓则继续用 `ci/` 暂存方案，覆盖
  只剩语法检查，应在 README 里如实说明，不要假装有完整 CI。
- **文档引用：** 外部若有人收藏了 `my-first-rag/tree/main/zhisuo-local-rag`
  的链接，拆分后会 404；根 README 留一段指向新仓的说明是唯一的
  缓解。知索内部文档的相对链接不受影响（结构整体上移）。
- **许可边界反而更清楚：** MIT 的 `LICENSE` 只在知索目录内，根目录
  没有 LICENSE，教程代码源自上游 `patchy631/ai-engineering-hub`
  示例并在根 README 致谢。拆分后「知索 MIT、教程为学习记录」
  的边界一目了然，避免误读为全仓 MIT。

## 迁移风险

1. **真实语料隐私规则丢失（最高优先级）。** `eval/README.md` 声称
   「`.gitignore` 已忽略 `eval/local/` 与 `*.private.jsonl`」，但这条
   规则实际只存在于**根** `.gitignore`（带 `zhisuo-local-rag/` 前缀）；
   知索自带的 `.gitignore` 里没有这两行。现状同仓时根规则生效、
   没有泄漏；但若原样把子目录搬进新仓，`eval/local/` 里的真实语料、
   问题集与数据库将不再被忽略，一次 `git add .` 就可能把个人资料
   推上 GitHub。对策：迁出前先把两行补进 `zhisuo-local-rag/.gitignore`
   并验证（哪怕暂时不拆，这也是让子项目自包含的正确修复），
   迁移验收时专门检查 `git status` 不出现 `eval/local/` 内容。
2. **新仓 CI 文件写入被拒。** 如上，App 无 workflows 权限时，
   `.github/workflows/ci.yml` 推送会被 403。后果只是 CI 暂不生效，
   不阻塞代码迁移；对策是所有者手动复制或授权后补推。在此之前
   不要宣称「CI 全绿」，只能说本地 `scripts/check.py` 等价检查通过。
3. **历史与 PR 记录不自动跟随。** 三种方案：
   - **快照复制**（App 可完成）：新仓从一个初始提交开始，文件齐全，
     但 PR #1、#3–#6 的讨论、blame 与提交历史留在旧仓。最简单，
     适合「产品从 v0.1.0 重新起步」的定位；旧仓保留知索目录的
     删除提交与指向新仓的说明，历史仍可查。
   - **`git subtree split` / filter-repo**（需所有者本地 git 凭据）：
     保留知索相关提交历史，但 PR 编号与讨论仍不迁移，且操作
     不可由 App 代劳。适合看重提交历史连续性的情况。
   - **不拆，继续子目录**：零迁移成本，代价是上文的定位混杂、
     CI 不生效、克隆路径别扭长期存在。
   本评估倾向快照复制：知索历史只有约 13 个提交、5 个 PR，
   价值主要在代码与文档本身；但这是所有者偏好问题，不替所有者定。
4. **双仓同步漂移。** 拆分后若旧仓还留着知索副本，两边都会被改、
   必然分叉。对策：迁移当天就在旧仓删除 `zhisuo-local-rag/` 并
   留链接说明，不设过渡期双写；或反之，决定不拆就不要建空仓占位。
5. **过期文档被原样搬运。** 知索 README「已知局限」仍说 PDF 需要
   额外解析层，WORK_REPORT 仍是 9 个测试、无 PDF 的旧状态，
   ROADMAP 阶段 1 仍写着「决定最终形态」。拆分是顺手修正的
   好时机，但不要让文档修正阻塞迁移本身；改写清单已列明。
6. **App 权限与授权范围。** App 不能新建仓库，也只能访问所有者
   在安装时勾选的仓库。新仓建好后必须把 App 的仓库选择加上新仓，
   否则推送会失败；这一步只能所有者在 GitHub 网页完成。

## 建议时机与前置条件

满足以下任一触发条件时执行拆分（不必等全部满足）：

- 准备对外分享知索、发布 v0.1.0 或写介绍文章；
- 开始 ROADMAP 阶段 2 真实语料验证（真实问题集与失败分类记录
  最好从一开始就长在新仓的 issue/PR 里，而不是先长在旧仓再搬）；
- 教程仓或知索任一侧出现第一个外部贡献者/使用者反馈。

执行前的前置条件（所有者动作，缺一不可）：

1. 决定新仓名称与可见性，并在 GitHub 网页创建空仓库；
2. 在 Muse GitHub App 的仓库选择中勾选新仓；
3. 决定历史方案（快照复制 / subtree split）；
4. 如希望 CI 立即生效，准备手动复制 `.github/workflows/ci.yml`
   或授予 App workflows 权限。

不拆也可以：若所有者决定长期同仓，建议至少先做两件小事——把
`eval/local/` 与 `*.private.jsonl` 补进知索自带 `.gitignore`
（让子项目自包含、消除风险 1 的隐患），并修正知索 README 的
PDF 过期说法。这两件与拆不拆无关，都是现状下的正确性修复。

## 迁移执行清单（将来执行时照此验收）

1. 迁出前：在旧仓补齐知索 `.gitignore` 隐私规则，跑
   `python scripts/check.py` 全绿（57 测试 + 评估 1.000）。
2. 所有者建仓、授权、定名与可见性、定历史方案。
3. 把 37（+本文 38）个文件按上表改写后推入新仓根目录；
   `.github/workflows/ci.yml` 若被 403 拒绝，如实记录、待所有者补。
4. 新仓回读目录与关键文件；在干净环境克隆新仓，跑
   `python -m unittest discover -s tests`（应为 57 个全过）、
   `python -m zhisuo demo`、示例评估（Recall@5 / MRR 1.000），
   并确认 `eval/local/` 内容不出现在 `git status`。
5. 旧仓删除 `zhisuo-local-rag/`，按上表改写根 README、
   `scripts/check.py`、`ci/` 与根 `.gitignore`，留指向新仓的链接；
   跑改写后的 `python scripts/check.py` 确认教程侧仍全绿。
6. 两仓各开 PR 合并、回读 `main`；check runs 若为 0，如实标注
   CI 未生效，不冒充通过。
7. 更新 ROADMAP 阶段 1 为已完成并记录新仓地址；同步工作空间卡片。

## 评估方法与证据

- 回读 `main` 提交列表（头为 `e17b2c6`，与任务预期一致）、
  开放 PR（无）、开放 Issue（无）、全仓目录树（55 个文件）。
- 逐文件下载全文后做跨界引用检索：教程侧引用知索的只有
  `scripts/check.py`、根 README、根 `.gitignore`、`ci/` 四处；
  知索侧引用教程的只有 README 克隆路径与两篇历史文档的文字叙述；
  两侧 Python import 无交叉。
- 本地实跑 `python scripts/check.py`：57 个测试全过，示例评估
  三项指标均为 1.000，退出码 0。
- 本评估未新建仓库、未移动文件；唯一落仓产物是本文。
