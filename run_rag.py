import asyncio
import time

from workflow import RAGWorkflow


async def ask(workflow, question, out):
    print(f"\n=== QUESTION: {question} ===", flush=True)
    out.write(f"\n=== QUESTION: {question} ===\n")
    t0 = time.time()
    result = await workflow.query(question)
    answer_parts = []
    async for chunk in result.async_response_gen():
        print(chunk, end="", flush=True)
        answer_parts.append(chunk)
    elapsed = time.time() - t0
    answer = "".join(answer_parts)
    print(f"\n--- answer took {elapsed:.1f}s ---", flush=True)
    out.write(answer + f"\n--- answer took {elapsed:.1f}s ---\n")
    out.flush()
    return answer


async def main():
    out = open("run-output.txt", "w", encoding="utf-8")
    t_start = time.time()

    workflow = RAGWorkflow(
        model_name="llama3.2:1b",
        embedding_model="BAAI/bge-small-en-v1.5",
    )
    print("Workflow created (LLM: ollama llama3.2:1b, embed: BAAI/bge-small-en-v1.5 local copy)", flush=True)
    out.write("Workflow created (LLM: ollama llama3.2:1b, embed: BAAI/bge-small-en-v1.5 local copy)\n")

    t0 = time.time()
    await workflow.ingest_documents("data")
    ingest_s = time.time() - t0
    print(f"--- ingest took {ingest_s:.1f}s ---", flush=True)
    out.write(f"--- ingest took {ingest_s:.1f}s ---\n")
    out.flush()

    a1 = await ask(workflow, "How was DeepSeek R1 trained?", out)
    a2 = await ask(workflow, "DeepSeek R1 用了什么方法提升推理能力？", out)

    total = time.time() - t_start
    print(f"\n=== DONE total {total:.1f}s ===", flush=True)
    out.write(f"\n=== DONE total {total:.1f}s ===\n")
    out.close()


if __name__ == "__main__":
    asyncio.run(main())
