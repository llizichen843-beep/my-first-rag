"""A polished local web UI served by the standard library only."""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .engine import ZhisuoEngine

MAX_BODY_BYTES = 256 * 1024

PAGE = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>知索 Zhisuo · 本地知识库</title>
<style>
  :root{color-scheme:dark;--bg:#0b1020;--card:rgba(255,255,255,.07);--line:rgba(255,255,255,.14);
  --text:#f4f6ff;--muted:#aab3d6;--accent:#7c9cff;--accent2:#39d0b2}
  *{box-sizing:border-box}body{margin:0;font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif;
  color:var(--text);background:radial-gradient(900px 500px at 15% -10%,#2b3a7a,transparent),
  radial-gradient(800px 500px at 100% 0,#0d4a43,transparent),var(--bg);min-height:100vh}
  main{max-width:920px;margin:0 auto;padding:42px 20px 70px}
  h1{font-size:44px;margin:0;letter-spacing:.02em}h1 span{color:var(--accent2)}
  .sub{color:var(--muted);margin:10px 0 26px;line-height:1.7}
  .card{background:var(--card);border:1px solid var(--line);border-radius:20px;padding:22px;
  backdrop-filter:blur(14px);box-shadow:0 20px 50px rgba(0,0,0,.28);margin-bottom:18px}
  .row{display:flex;gap:12px}input,textarea{width:100%;border:1px solid var(--line);border-radius:14px;
  background:rgba(0,0,0,.25);color:var(--text);padding:14px 16px;font-size:16px;outline:none}
  input:focus,textarea:focus{border-color:var(--accent)}
  button{border:0;border-radius:14px;padding:0 24px;font-size:16px;font-weight:650;cursor:pointer;
  color:#07101f;background:linear-gradient(135deg,var(--accent),var(--accent2))}
  button:disabled{opacity:.55;cursor:wait}.ghost{background:transparent;color:var(--text);border:1px solid var(--line)}
  .examples{display:flex;flex-wrap:wrap;gap:9px;margin-top:14px}
  .chip{padding:8px 12px;border-radius:999px;border:1px solid var(--line);color:var(--muted);
  background:transparent;font-size:14px;font-weight:500}
  .stats{display:flex;gap:22px;flex-wrap:wrap;color:var(--muted);font-size:14px}
  .stats b{color:var(--text);font-size:20px;margin-right:5px}
  #answer{white-space:pre-wrap;line-height:1.85;font-size:16px}
  .badge{display:inline-block;padding:3px 10px;border-radius:999px;font-size:13px;margin-bottom:12px;
  border:1px solid var(--line);color:var(--accent2)}
  .cite{border-top:1px solid var(--line);padding:14px 0}.cite:first-of-type{border-top:0}
  .cite h3{margin:0 0 6px;font-size:15px}.cite p{margin:0;color:var(--muted);line-height:1.7;
  display:-webkit-box;-webkit-line-clamp:4;-webkit-box-orient:vertical;overflow:hidden}
  .meta{font-size:13px;color:var(--accent);margin-bottom:5px}
  details summary{cursor:pointer;color:var(--muted)}form{display:grid;gap:12px;margin-top:16px}
  form button{height:46px}.hidden{display:none}.error{color:#ff9b9b}
  @media(max-width:640px){h1{font-size:34px}.row{flex-direction:column}button{height:50px}}
</style>
</head>
<body><main>
  <h1>知索 <span>Zhisuo</span></h1>
  <p class="sub">本地优先的中文知识库问答。资料不出你的电脑，每条回答都带出处；证据不足时，它会明确说不知道，而不是编造。</p>

  <section class="card">
    <div class="row">
      <input id="q" placeholder="问你的知识库一个问题…" autocomplete="off">
      <button id="ask">提问</button>
    </div>
    <div class="examples" id="examples"></div>
  </section>

  <section class="card"><div class="stats" id="stats">正在加载知识库…</div></section>

  <section class="card hidden" id="result">
    <span class="badge" id="confidence"></span>
    <div id="answer"></div>
    <h2 style="font-size:18px;margin:24px 0 4px">引用来源</h2>
    <div id="citations"></div>
  </section>

  <section class="card">
    <details>
      <summary>＋ 添加一条笔记到知识库</summary>
      <form id="noteForm">
        <input id="noteTitle" placeholder="标题" maxlength="120">
        <textarea id="noteBody" rows="6" placeholder="把要记住的内容写在这里…"></textarea>
        <div class="row"><button type="submit">保存并索引</button>
        <button type="button" class="ghost" id="reindex">重新索引原目录</button></div>
        <div id="noteStatus" class="sub" style="margin:0"></div>
      </form>
    </details>
  </section>
</main>
<script>
const $=id=>document.getElementById(id);
const examples=["什么是 RAG？它为什么能减少幻觉？","BM25 和 TF-IDF 有什么区别？","怎样用间隔重复提高记忆？","个人财务里为什么要留应急基金？"];
examples.forEach(text=>{const b=document.createElement("button");b.className="chip";b.textContent=text;
  b.onclick=()=>{$("q").value=text;ask()};$("examples").appendChild(b)});
async function loadStats(){const s=await (await fetch("/api/stats")).json();
  $("stats").textContent="";
  [["文档",s.documents],["知识片段",s.chunks],["字符",s.characters.toLocaleString()]].forEach(([label,value])=>{
    const span=document.createElement("span");const b=document.createElement("b");b.textContent=value;
    span.append(b,document.createTextNode(label));$("stats").appendChild(span)});}
async function ask(){const q=$("q").value.trim();if(!q)return;
  $("ask").disabled=true;$("ask").textContent="检索中…";
  try{const data=await (await fetch("/api/ask?q="+encodeURIComponent(q))).json();
    $("result").classList.remove("hidden");
    const labels={high:"证据充足",medium:"证据较好",low:"证据较弱",insufficient:"证据不足"};
    $("confidence").textContent=labels[data.confidence]||data.confidence;
    $("answer").textContent=data.answer;
    const box=$("citations");box.textContent="";
    data.citations.forEach(c=>{const div=document.createElement("div");div.className="cite";
      const meta=document.createElement("div");meta.className="meta";
      meta.textContent=`[${c.index}] ${c.citation} · 覆盖率 ${Math.round(c.coverage*100)}%`;
      const h=document.createElement("h3");h.textContent=c.title+(c.heading?" · "+c.heading:"");
      const p=document.createElement("p");p.textContent=c.text;
      div.append(meta,h,p);box.appendChild(div)});
    $("result").scrollIntoView({behavior:"smooth",block:"start"});
  }catch(e){$("result").classList.remove("hidden");$("answer").innerHTML="";
    $("answer").textContent="请求失败，请确认本地服务仍在运行。";$("answer").className="error"}
  finally{$("ask").disabled=false;$("ask").textContent="提问"}}
$("ask").onclick=ask;$("q").addEventListener("keydown",e=>{if(e.key==="Enter")ask()});
$("noteForm").addEventListener("submit",async e=>{e.preventDefault();
  const r=await fetch("/api/notes",{method:"POST",headers:{"Content-Type":"application/json"},
    body:JSON.stringify({title:$("noteTitle").value,content:$("noteBody").value})});
  const data=await r.json();
  $("noteStatus").textContent=r.ok?("已保存："+data.source):(data.error||"保存失败");
  if(r.ok){$("noteTitle").value="";$("noteBody").value="";loadStats()}});
$("reindex").onclick=async()=>{const r=await fetch("/api/reindex",{method:"POST"});
  const data=await r.json();
  $("noteStatus").textContent=r.ok?`索引完成：新增/更新 ${data.indexed}，跳过 ${data.skipped}，移除 ${data.removed}`:(data.error||"无法重新索引");
  loadStats()};
loadStats();
</script></body></html>
"""


def make_handler(engine: ZhisuoEngine, root: str | Path | None = None):
    class Handler(BaseHTTPRequestHandler):
        server_version = "Zhisuo/0.1"

        def log_message(self, format: str, *args) -> None:  # keep terminal clean
            return

        def _send_json(self, payload: dict, status: int = 200) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _send_html(self) -> None:
            body = PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'",
            )
            self.end_headers()
            self.wfile.write(body)

        @staticmethod
        def _top_k(params: dict) -> int:
            try:
                return max(1, min(20, int(params.get("k", ["5"])[0])))
            except ValueError:
                return 5

        def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
            parsed = urlparse(self.path)
            params = parse_qs(parsed.query)
            if parsed.path == "/":
                self._send_html()
            elif parsed.path == "/api/stats":
                self._send_json(engine.stats())
            elif parsed.path in {"/api/ask", "/api/search"}:
                query = params.get("q", [""])[0].strip()
                if not query:
                    self._send_json({"error": "missing query parameter q"}, 400)
                    return
                if len(query) > 1000:
                    self._send_json({"error": "query is too long"}, 400)
                    return
                if parsed.path == "/api/ask":
                    self._send_json(engine.ask(query, top_k=self._top_k(params)).as_dict())
                else:
                    results = engine.search(query, top_k=self._top_k(params))
                    self._send_json({"query": query, "results": [r.as_dict() for r in results]})
            else:
                self._send_json({"error": "not found"}, 404)

        def do_POST(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            # A malformed or negative Content-Length must get a JSON error,
            # not crash the handler (empty reply + traceback) or make
            # rfile.read(-1) block until the client goes away.
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                self._send_json({"error": "invalid Content-Length header"}, 400)
                return
            if length < 0:
                self._send_json({"error": "invalid Content-Length header"}, 400)
                return
            if length > MAX_BODY_BYTES:
                self._send_json({"error": "request body is too large"}, 413)
                return
            raw = self.rfile.read(length) if length else b""
            if parsed.path == "/api/notes":
                try:
                    payload = json.loads(raw.decode("utf-8") or "{}")
                    if not isinstance(payload, dict):
                        raise ValueError("request body must be a JSON object")
                    title = payload.get("title", "")
                    content = payload.get("content", "")
                    if not isinstance(title, str) or not isinstance(content, str):
                        raise ValueError("title and content must be strings")
                    source = engine.add_note(title, content)
                except (ValueError, UnicodeDecodeError) as exc:
                    self._send_json({"error": str(exc)}, 400)
                    return
                self._send_json({"source": source}, 201)
            elif parsed.path == "/api/reindex":
                if root is None:
                    self._send_json({"error": "no source directory was configured for this server"}, 400)
                    return
                report = engine.index_path(root)
                self._send_json(report.as_dict())
            else:
                self._send_json({"error": "not found"}, 404)

    return Handler


def serve(
    engine: ZhisuoEngine,
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
    root: str | Path | None = None,
) -> None:
    if isinstance(port, bool) or not isinstance(port, int) or not 0 <= port <= 65535:
        raise ValueError(f"port must be an integer between 0 and 65535: {port!r}")
    server = ThreadingHTTPServer((host, port), make_handler(engine, root))
    print(f"知索正在运行：http://{host}:{server.server_address[1]}  (Ctrl+C 停止)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")
    finally:
        server.server_close()
