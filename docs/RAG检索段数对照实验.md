# RAG 检索段数对照实验：3 段、5 段、8 段，答案会怎么变

实验时间：2026-11-26
实验对象：上次跑通的本地 RAG（AI Engineering Hub 的 simple-rag-workflow），全程本地运行，无 API key，资料没有发到任何外部服务。

## 一、实验设置

只改一个变量：每次检索取回的段数（similarity_top_k）。其余全部保持不变。

| 项目 | 设置 |
|---|---|
| 资料 | DeepSeek-R1 论文 PDF（与上次同一份） |
| 切分结果 | 全文共切成 25 段 |
| 向量模型 | bge-small-en-v1.5（本地） |
| 生成模型 | llama3.2:1b（本地 Ollama，上次验证过的同一设置） |
| 生成温度 | 0（本次特意固定，让差异只来自检索段数，而不是抽签运气） |
| 对比档位 | top_k = 3、5、8 |
| 测试问题 | 沿用上次的两个问题（见下） |

每档还记录了两个幕后数据：取回段落的相似度分数（越高越相关），和实际喂给模型的文字总量（字符数）。

## 二、逐题对比

### 问题 1（英文）：How was DeepSeek R1 trained?

| 档位 | 答案原文 | 点评 |
|---|---|---|
| 3 段 | "DeepSeek-R1 was trained via large-scale reinforcement learning (RL) without supervised fine-tuning (SFT) as a preliminary step." | 一句话直达要点，和论文摘要的说法一致 |
| 5 段 | "The self-evolution process of DeepSeek-R1-Zero is a fascinating demonstration of how RL can drive a model to improve its reasoning capabilities autonomously. By initiating RL directly from the base model, we can closely monitor the model's progression without the influence of the supervised fine-tuning stage..." | 跑偏了：讲的是 R1-Zero 的自我进化过程，没有正面回答 R1 怎么训练 |
| 8 段 | "DeepSeek-R1 was trained via large-scale reinforcement learning (RL) without supervised fine-tuning (SFT) as a preliminary step." | 又回到了正确的一句话，但耗时最长 |

幕后数据：

| 档位 | 相似度分数 | 喂入字符数 | 生成耗时 |
|---|---|---|---|
| 3 段 | 0.804 / 0.789 / 0.787 | 5,494 | 72.6 秒 |
| 5 段 | 上面 3 个 + 0.773 / 0.771 | 9,761 | 49.8 秒 |
| 8 段 | 上面 5 个 + 0.771 / 0.769 / 0.765 | 19,172 | 89.4 秒 |

### 问题 2（中文）：DeepSeek R1 用了什么方法提升推理能力？

| 档位 | 答案原文 | 点评 |
|---|---|---|
| 3 段 | "根据提供的文本信息，DeepSeek-R1 的推理能力提升了通过使用大规模的重力学习（RL）技术进行训练，而不是通过 supervised fine-tuning（SFT）。" | 意思对，但“重力学习”是 1B 小模型把“强化学习”译错了（上次就发现它中文弱） |
| 5 段 | "根据提供的文本信息，DeepSeek-R1采用了多阶段训练和冷-start数据的方法来提升推理能力。" | 换了个侧面，也对：这正是 R1 区别于 R1-Zero 的真实做法（冷启动数据 + 多阶段训练）。多取的段落把论文里讲 R1 完整流程的部分带进来了 |
| 8 段 | 见下方原文 | 明显变差：格式标记泄漏、内容重复、还把事实弄混了 |

8 段的答案原文（问题最严重的一个，完整保留）：

> |special_token|<reasoning_process>|special_token|<summary>,
>
> DeepSeek-R1-Zero采用了多阶段训练和冷-start数据的方法来提升推理能力。该方法包括:
>
> 1. **冷-start数据的使用**: DeepSeek-R1-Zero使用了大量的冷-start数据来提升推理能力。
> 2. **多阶段训练**:该方法采用了多阶段训练，包括初期冷-start数据和后续的冷-start数据。
> 3. **Group Relative Policy Optimization (GRPO)**: DeepSeek-R1-Zero使用了GRPO算法来优化推理策略。
>
> |special_token|<reasoning_process>|special_token|<summary>,
>
> DeepSeek-R1采用了多阶段训练和冷-start数据的方法来提升推理能力。（后面又重复了一遍几乎相同的三条）

错在哪：冷启动数据是 R1 才引入的，R1-Zero 恰恰是“没有冷启动、直接纯 RL”——答案把两者弄反了。而且生成耗时 122.4 秒，是三档里最慢的。

幕后数据：

| 档位 | 相似度分数 | 喂入字符数 | 生成耗时 |
|---|---|---|---|
| 3 段 | 0.837 / 0.831 / 0.828 | 5,984 | 53.5 秒 |
| 5 段 | 上面 3 个 + 0.823 / 0.817 | 10,526 | 52.4 秒 |
| 8 段 | 上面 5 个 + 0.807 / 0.802 / 0.801 | 18,484 | 122.4 秒 |

## 三、为什么段数越多不一定越好

这次实验里四个原因都能直接看到证据：

**1. 相似度高 ≠ 含有答案。**
分数从第 1 段的 0.80 掉到第 8 段的 0.765，看起来只差一点点，但“相关”和“能回答问题”是两回事。第 4 到 8 段讲的是 R1-Zero 的细节、实验过程之类与问题沾边但不给答案的内容。问题 1 在 5 段时跑偏，就是被这种“沾边段落”带走的。

**2. 真正的答案段早就排在最前面了。**
两个问题的答案都藏在前 3 段里（分数最高的那几段）。多取的段落没有带来新信息，只是增加了干扰。这时调大 top_k 的收益是零，成本却是实打实的。

**3. 上下文装不下，只能分批“传话”，越传越走样。**
这个小模型的上下文只有 2048 个 token。喂入字符从 5 千涨到 1.9 万后，CompactAndRefine 只能把材料分批压缩、再综合——相当于传话游戏：每转述一轮，小模型就丢一点、错一点。问题 2 的 8 段答案里格式标记泄漏、段落重复、R1 和 R1-Zero 弄混，都是传话传乱了的表现。

**4. 质量不是单调变化的。**
问题 1 是 3 段好、5 段偏、8 段又对；问题 2 是 5 段换了个正确侧面、8 段最差。段数增加带来的不是“稳步变好或变差”，而是波动变大：材料越多，小模型每次“抓主线”的结果越不稳定。

**结论**：对这篇论文、这类“答案集中在一两段里”的问题，top_k = 3 就是合适的档位。什么时候才值得调大？当问题需要跨章节综合（比如“比较 R1 和 R1-Zero 的全流程”），或者你先检查了取回结果、发现答案段根本没进前几名的时候。判断顺序应该是先看检索质量，再动段数。

## 四、手写检索替代做法：不用向量，用关键词打分

向量检索是“按意思找”。其实还有一条更老的路：**按词找**，用 TF-IDF 打分，纯 Python 三十行就能写完，不用任何模型：

```python
import math, re
from collections import Counter

def tokens(text):
    # 英文按词切；中文按单字和相邻两字组切（简易分词）
    words = re.findall(r"[a-z0-9]+", text.lower())
    chars = re.findall(r"[\u4e00-\u9fff]", text)
    bigrams = [chars[i] + chars[i+1] for i in range(len(chars) - 1)]
    return words + chars + bigrams

chunks = [...]  # 切好的段落列表，来源同实验里的 25 段
chunk_tokens = [tokens(c) for c in chunks]
N = len(chunks)

# IDF：一个词出现在越少的段落里，越能说明问题
df = Counter()
for toks in chunk_tokens:
    for t in set(toks):
        df[t] += 1
idf = {t: math.log((N + 1) / (c + 1)) + 1 for t, c in df.items()}

def search(query, top_k=3):
    q = set(tokens(query))
    scores = []
    for i, toks in enumerate(chunk_tokens):
        tf = Counter(toks)
        s = sum(tf[t] * idf.get(t, 0) for t in q)  # 命中词的 TF×IDF 求和
        scores.append((s, i))
    scores.sort(reverse=True)
    return [i for s, i in scores[:top_k] if s > 0]
```

原理就三步，和向量检索对照着看：

- 向量检索把每段变成一串数字（向量），比“方向像不像”；TF-IDF 不学语义，只数词：问题里的词在哪段出现得多、而且这个词平时越罕见，那一段分越高。
- 罕见词权重高（IDF 的作用）：满篇都是的“模型”二字几乎不给分，“GRPO”“冷启动”这种词一命中就大幅加分。
- 各取所长：找专有名词、数字、确切说法时，关键词法又快又准，还不会像向量那样把“意思相近但没答案”的段落排前面；找“换了种说法”的内容时，向量法更强。真实系统里常见的做法是两路一起上、合并结果（叫混合检索）。

## 五、复现方法

把 workflow 检索那一步的 similarity_top_k 改成想要的数字，重跑同样的问题即可；本次实验的脚本和全部原始结果（每档的答案、分数、耗时）都留在本地，随时可以再跑一遍核对。
