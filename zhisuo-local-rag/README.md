# 知索 Zhisuo

**本地优先、带引用的中文知识库问答引擎。零第三方依赖，资料不出你的电脑。**

把笔记、文档、代码放进一个文件夹，知索就能回答关于它们的问题——每条结论都标注来源文件与行号；证据不足时，它会明确说不知道，而不是编造。

> 为什么做这个？大多数 RAG 教程要么依赖付费 API 和向量数据库，要么只是一个不能真正使用的演示。知索证明：只用 Python 标准库，也能做出一个可评估、可解释、能长期使用的个人知识库。

## 快速开始

不需要安装任何依赖（Python ≥ 3.10）：

```bash
git clone https://github.com/llizichen843-beep/my-first-rag.git
cd my-first-rag/zhisuo-local-rag

# 一条命令看演示：索引内置示例并回答一个问题
python -m zhisuo demo

# 打开 Web 界面（默认 http://127.0.0.1:8765）
python -m zhisuo serve --root examples/knowledge
```

索引你自己的资料：

```bash
python -m zhisuo index ~/Documents/notes        # 增量索引，重复运行只处理变化的文件
python -m zhisuo ask "我上次定的旅行预算是多少？"
python -m zhisuo search "预算" --top-k 3
python -m zhisuo stats
```

也可以安装为命令：`pip install -e .`，之后直接用 `zhisuo ask "..."`。

## 它是怎么工作的

```mermaid
flowchart LR
    A[文档目录<br/>md/txt/html/csv/json/pdf/代码] --> B[增量索引<br/>哈希去重 · SQLite]
    B --> C[标题感知分块<br/>保留文件与行号]
    C --> D1[BM25<br/>精确词面匹配]
    C --> D2[TF-IDF 余弦<br/>主题相似度]
    D1 --> E[倒数排名融合 RRF]
    D2 --> E
    E --> F[MMR 去重]
    F --> G{证据足够?}
    G -- 是 --> H[抽取式回答<br/>逐句带引用]
    G -- 否 --> I[明确拒答]
```

关键设计：

- **中文分词无需词典**：汉字单字 + 双字词组，兼顾召回与短语匹配；英文按词切分。
- **混合检索**：BM25 抓专有名词与编号，TF-IDF 抓主题相似度，RRF 融合两路排名，MMR 避免结果全是近重复片段。可选注入嵌入 provider 后，向量余弦作为第三路加入同一融合（默认关闭，见下文）。
- **引用优先**：默认抽取式回答，每句话都来自原文并标注 `[编号]`，引用可追溯到文件与行号，因此不会凭空编造。
- **会拒答**：按查询词覆盖率评估证据强度，太弱就明确说没有足够证据，并给出置信度等级。
- **增量索引**：文件哈希比对，未变化跳过、已删除移除；整个知识库就是一个 SQLite 文件。
- **兼容旧编码与网页**：自动处理 UTF-8 与 GB18030，HTML 会剥离脚本与样式只留正文。
- **可评估**：内置评估命令，输出 Recall@k、MRR 与关键词命中率，改动效果可量化。
- **可备份**：`zhisuo backup <目录>` 生成一致性副本与校验清单，`zhisuo restore <目录>` 校验后恢复，默认拒绝覆盖已有数据库。

## 评估检索质量

```bash
python -m zhisuo index examples/knowledge
python -m zhisuo eval examples/eval.jsonl
```

评估集是 JSONL，每行一个问题：

```json
{"question": "什么是 RAG？", "expected_sources": ["rag.md"], "expected_keywords": ["检索增强生成"]}
```

## 可选：嵌入融合（第三路检索信号）

默认检索是 BM25 + TF-IDF 两路，行为与此前版本完全一致。注入一个嵌入
provider 后，向量余弦排名会作为第三路加入 RRF 融合；这一路对每个片段都
打分，因此与查询没有共同词面的片段（如同义改写）也能被召回。片段向量只
在内存中计算、每次索引刷新时重算，不落盘；查询成本为
O(片段数 × 向量维度)，适合个人规模知识库。

知索不内置任何模型权重、也不联网下载。真实语义向量需要你自己提供
provider——任何带 `embed(texts) -> 向量序列` 方法的对象都可以：

```python
from zhisuo import ZhisuoEngine

class MyProvider:  # 内部接你本地的嵌入模型
    name = "my-local-embedding-model"
    def embed(self, texts):
        return [model.encode(text) for text in texts]

engine = ZhisuoEngine("kb.db", embedding_provider=MyProvider(),
                      embedding_weight=1.0,      # 相对每路词面信号的 RRF 权重
                      embedding_min_score=0.0)   # 只计入高于此余弦的片段
```

provider 返回的向量会做严格校验（数量、维度一致性、有限数值），不合格
直接报错，不会静默污染排序。纯嵌入命中的片段词面覆盖率为 0，置信度按
保守规则处理：余弦 ≥ 0.6 时以 low 置信度回答，否则仍拒答（各模型余弦
尺度不同，这个阈值只是启发式）。

没有模型时也可以先试内置的离线哈希特征向量：

```bash
python -m zhisuo search "向量检索" --embedding hashing
python -m zhisuo eval examples/eval.jsonl --embedding hashing
```

**它不是语义模型**：`HashingFeatureEmbedder` 是确定性的字符 n-gram 哈希
特征（零依赖、离线、跨机器结果一致），只衡量字符重叠，对拼写变体、部分
短语匹配有帮助，识别不了无共同字符的同义词（如“汽车”与“轿车”只共享
“车”）。它的用途是把融合链路跑通、做对照评估，不要把它当语义检索用。

小样本实测（如实记录，样本很小、无统计意义）：内置示例集 8 题，
关闭与开启 hashing 均为 Recall@5 / MRR / 关键词命中 1.000；另用 8 道
自拟改写题测同一示例语料，关闭时 Recall@5 / MRR 为 1.000 / 1.000，
开启 hashing（权重 1.0）反而降为 0.875 / 0.875——字符重叠噪声在小语料
上会挤掉正确片段。结论：hashing 默认关闭是对的；真实语义 provider 的
收益需要在真实语料问题集上单独验证，不能从这里外推。

## 可选：接入大模型改写

默认回答是抽取式的，准确但偏“摘抄”。如果你有 OpenAI 兼容接口的密钥，可以让模型基于同一批证据组织语言（引用要求不变，失败自动回退抽取式）：

```bash
export ZHISUO_LLM_API_KEY="..."
export ZHISUO_LLM_MODEL="your-model"
# 可选：export ZHISUO_LLM_BASE_URL="https://api.openai.com/v1"
python -m zhisuo ask "什么是 RAG？" --llm
```

密钥只从环境变量读取，绝不写入代码或数据库。

## Web 界面

`serve` 启动一个本地页面：提问、查看引用卡片与置信度、添加笔记、重新索引。服务默认只监听 `127.0.0.1`，并带有请求大小限制、CSP 与输出转义。非法请求（坏的 `Content-Length`、非对象 JSON、`title`/`content` 非字符串等）返回 JSON 错误与 400，不会让连接无响应断掉。JSON API：

| 接口 | 说明 |
|---|---|
| `GET /api/ask?q=...&k=5` | 提问，返回回答、置信度与引用 |
| `GET /api/search?q=...&k=5` | 只检索 |
| `GET /api/stats` | 文档与片段统计 |
| `POST /api/notes` | 添加笔记 `{"title": "...", "content": "..."}` |
| `POST /api/reindex` | 重新索引启动时指定的目录 |

## 项目结构

```
zhisuo/
  tokenizer.py   中文单字+双字词组分词
  chunking.py    标题感知分块与行号溯源
  store.py       SQLite 增量索引
  retrieval.py   BM25 + TF-IDF (+ 可选嵌入) + RRF + MMR
  pdf.py         零依赖文本型 PDF 提取（加密/扫描型 PDF 明确报错，不做 OCR）
  embedding.py   嵌入 provider 接口与离线哈希特征向量（非语义模型）
  answer.py      抽取式引用回答、拒答、可选 LLM 改写
  evaluate.py    Recall@k / MRR 评估
  web.py         本地 Web 界面与 JSON API
  cli.py         命令行入口
examples/        示例知识库与评估集
eval/            真实语料验证脚手架（真实数据只放 eval/local/，已被忽略）
docs/            架构、路线图、拆分评估与 v1.0 发布检查单
tests/           单元与集成测试
```

## 运行测试

```bash
python -m unittest discover -s tests -v
```

## 已知局限与下一步

- 抽取式回答不会做跨文档推理；接入 LLM 后可改善，但引用校验仍可加强。
- TF-IDF 与内置 hashing 都是词面相似度，不是语义向量；同义改写（如“汽车”与“轿车”）召回有限。嵌入 provider 注入与三路融合已就绪，但知索不内置语义模型权重，真实模型的收益尚待真实语料验证。
- 支持文本类文件与文本型 PDF（零依赖提取，含中文 ToUnicode）；加密 PDF、扫描/图片型 PDF（无文本层）会明确报错、不做 OCR；Office 文档尚不支持。
- 索引在内存中重建，适合个人规模（数万片段）；更大规模应换成持久化倒排索引。

## License

MIT
