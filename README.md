# My First RAG — 我的第一个本地 RAG 项目

> My first local RAG (retrieval-augmented generation) project: a beginner build that runs fully on my own machine with Ollama + LlamaIndex, no API key — plus two small retrieval experiments I ran on top of it.

这是我（GitHub 新手，还在学编程）跑通的第一个本地 AI 项目：在自己电脑上搭一个"先查资料、再回答"的问答系统。所有东西都在本地运行，不需要任何付费 API 密钥。

## 出处与致谢

本项目的基础代码来自开源项目 [patchy631/ai-engineering-hub](https://github.com/patchy631/ai-engineering-hub) 里的 `simple-rag-workflow` 示例（LlamaIndex + Ollama）。我做的事情是：把它在内存很小的机器上真正跑通、修掉爆内存的问题，再在它上面加了两个自己的检索实验。原项目的说明请看上游仓库，这里不重复搬运。

## 它是怎么工作的

1. 把 `data/` 文件夹里的文档（我实验时用的是 DeepSeek 的论文 PDF）切成小段（chunk）；
2. 每段算出一个向量，存进本地索引；
3. 提问时，先按相似度找出最相关的几段，再把这几段连同问题一起交给本地小模型（llama3.2:1b）生成答案。

核心文件：

| 文件 | 作用 |
| --- | --- |
| `workflow.py` | RAG 主流程（向量检索版），用 LlamaIndex 的 Workflow 写法 |
| `workflow.ipynb` | 上游示例的 notebook 版 |
| `run_rag.py` | 一键验证脚本：入库 + 问两个 DeepSeek 问题并计时 |
| `rag_tfidf.py` | 我自己加的 TF-IDF 关键词检索版，可与向量检索切换对比 |
| `evaluation.ipynb` / `eval-data/` | 上游示例自带的评估 notebook 和样例数据 |
| `docs/` | 我的三份中文记录（走读 + 两次实验对照） |

## 怎么跑起来

前置：Python 3.10+，并安装 [Ollama](https://ollama.com)。

```bash
pip install -r requirements.txt

# 拉取小模型（约 1.3 GB），并启动 Ollama 服务
ollama pull llama3.2:1b
ollama serve
```

把你想问的 PDF 放进 `data/` 文件夹，然后：

```bash
python run_rag.py        # 向量检索版
python rag_tfidf.py      # TF-IDF 关键词检索版（跑实验的两个问题）
python rag_tfidf.py "你的问题"   # 用 TF-IDF 检索回答任意一个问题
```

嵌入模型 `BAAI/bge-small-en-v1.5` 会在第一次运行时自动从 HuggingFace 下载。

### 一个真实踩过的坑：context_window=2048

`llama3.2:1b` 在 Ollama 里的默认上下文是 131072 个 token，启动时要预分配约 4 GiB 的 KV 缓存。在我这台约 6 GiB 内存的机器上，第一次提问时模型进程直接被系统杀掉。把上下文改成 2048（`workflow.py` 里已经改好）后完全够用——每次只喂检索到的几段文字加一个问题。**内存小的机器跑本地模型，先看上下文长度。**

## 我做的两个实验

问题始终是同一组、资料始终是同一篇 DeepSeek 论文、生成设置完全相同，只改一个变量。

### 实验一：检索段数 3 vs 5 vs 8

结论：**喂得越多 ≠ 答得越好。** 能答出问题的关键段落本来就排在前 3 名；喂 5 段时英文答案开始跑偏，喂 8 段时中文答案明显变差（格式标记泄漏、内容重复、把 R1 和 R1-Zero 的事实搞混），而且最慢。先看检索质量，再考虑加段数。

### 实验二：TF-IDF 关键词检索 vs 向量检索

我把对照文档里手写的 TF-IDF 检索（英文按词、中文按单字+双字组切分）真正接进了这个 RAG，做成可切换的选项。结论：**这个 1B 模型的中文弱，是生成的问题，不是检索的问题。** 两种检索都把含答案的段落找对了，向量版却还是把"强化学习"写成了"重力学习"；换 TF-IDF 后误译消失，但只是因为模型绕开中文词、直接留了英文原文。TF-IDF 检索本身快约 10 倍，但相对几十秒的生成时间可以忽略。想真正修好中文，得换更大的模型（上游默认的 3B 当时装不进我的内存）。

两次实验的完整记录（逐题答案原文、耗时、分析）在 `docs/` 里：

- `docs/第一个本地RAG项目走读.md` — 项目原理走读 + 爆内存问题的全过程
- `docs/RAG检索段数对照实验.md` — 实验一
- `docs/TFIDF与向量检索对照.md` — 实验二
- `docs/大模型是否改善中文回答.md` — 实验三：换 3B 大模型能否修好中文回答

## 说明

- `data/` 里的实验 PDF（DeepSeek 论文，约 1.3 MB）没有上传到这个仓库，想复现实验的话自己放一篇 PDF 进去即可。
- 嵌入模型的二进制文件、虚拟环境和运行日志同样没有上传，靠 `requirements.txt` 就能重建环境。
- 本仓库上传的 `run_rag.py` / `rag_tfidf.py` 只把我本地的绝对路径改成了相对路径，逻辑和实验时完全一致。

## 知索 PDF 支持

`zhisuo-local-rag/` 的知索引擎可直接索引文本型 PDF（零第三方依赖）：

```bash
cd zhisuo-local-rag
python -m zhisuo index /path/to/docs   # 目录里的 .pdf 会一并索引
python -m zhisuo ask "你的问题"        # 引用带页码，如 paper.pdf p.3:1-5
```

边界（明确报错，不编造文本）：扫描/图片型 PDF 没有文本层，会报告
`no extractable text layer`（需要先 OCR）；加密 PDF 不支持；版面按内容流
顺序近似，多栏阅读顺序可能与视觉顺序不同。中文 CID 字体经 `ToUnicode`
映射提取；单个 PDF 上限 20 MB、2000 页。

## 知索嵌入融合（可选，默认关闭）

`zhisuo-local-rag/` 的检索现在支持可选的第三路嵌入信号，与 BM25 + TF-IDF
一起做 RRF 融合：不配置时行为与原版完全一致；通过 Python API 注入带
`embed(texts)` 方法的 provider 即可接自己的本地嵌入模型（知索不内置权重、
不联网）。命令行 `--embedding hashing` 是离线字符 n-gram 哈希特征向量，
**只是词面重叠、不是语义模型**，小样本实测无增益甚至略降（详见
`zhisuo-local-rag/README.md` 的实测记录），默认关闭。

## 本地检查与 CI

一条命令跑完所有不需要 Ollama / 网络的验证（教程代码语法检查 + 知索测试 + 知索示例评估）：

```bash
python scripts/check.py
```

GitHub Actions 工作流文件在 `ci/ci.yml`，启用方法见 `ci/README.md`。
