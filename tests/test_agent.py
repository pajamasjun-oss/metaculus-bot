"""Free tests of agent.py: a fake AI server on this PC plays the model and breaks on purpose. Run: python tests/test_agent.py"""
import asyncio
import json
import os
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.stdout.reconfigure(encoding="utf-8")
os.environ["OPENROUTER_API_KEY"] = "test-key"
import agent  # noqa: E402

SEEN: list[dict] = []
SCRIPT = None  # function(body, n) -> (http status, json)
BALANCE = 20.0
SEARCH = None


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, obj):
        b = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
        try:
            self.send_response(code)
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
        except OSError:
            pass

    def do_GET(self):
        self._send(200, {"data": {"total_credits": BALANCE, "total_usage": 0}})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if body.get("plugins"):
            return self._send(*SEARCH(body))
        SEEN.append(body)
        self._send(*SCRIPT(body, len(SEEN)))


def say(text, cost=0.02, finish="stop"):
    return 200, {"choices": [{"message": {"role": "assistant", "content": text}, "finish_reason": finish}], "usage": {"cost": cost}}


def call(*calls, cost=0.02):
    t = [{"id": f"c{i}", "type": "function", "function": {"name": n, "arguments": a if isinstance(a, str) else json.dumps(a)}}
         for i, (n, a) in enumerate(calls)]
    return 200, {"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": t, "reasoning_details": [{"sig": "keep"}]},
                              "finish_reason": "tool_calls"}], "usage": {"cost": cost}}


def found(body):
    e = body["plugins"][0]["engine"]
    if e == "native":
        return 200, {"choices": [{"message": {"content": "fact from openai\nsee metaculus.com for 12%", "annotations": [
            {"type": "url_citation", "url_citation": {"url": u, "title": "t"}} for u in ("https://openai.example/a", "https://www.metaculus.com/q/1")]}}],
            "usage": {"cost": 0.01}}
    return 200, {"choices": [{"message": {"content": "x", "annotations": [
        {"type": "url_citation", "url_citation": {"url": f"https://{e}.example/a", "title": e, "content": f"fact from {e}"}},
        {"type": "url_citation", "url_citation": {"url": "https://same.example/", "title": "same", "content": "shared"}},
        {"type": "url_citation", "url_citation": {"url": "https://www.metaculus.com/q/1", "title": "no", "content": "forbidden"}}]}}],
        "usage": {"cost": 0.01}}


def go(script, prompt="Q", **limits):
    global SCRIPT
    SCRIPT = script
    SEEN.clear()
    agent._shared.clear()
    old = {k: getattr(agent, k) for k in limits}
    for k, v in limits.items():
        setattr(agent, k, v)
    fb = []

    async def plain(self, p, system_prompt=None):
        fb.append(p)
        return "PLAIN"
    agent.GeneralLlm.invoke, keep = plain, agent.GeneralLlm.invoke
    try:
        out = asyncio.run(agent.AgentLlm(model="openrouter/anthropic/x").invoke(prompt))
    finally:
        agent.GeneralLlm.invoke = keep
        for k, v in old.items():
            setattr(agent, k, v)
    return out, fb


def told(b):  # the bot asked for the final answer
    return any(m["role"] == "user" and str(m["content"]).startswith("Research time is over") for m in b["messages"][2:])


def tool_msgs():
    return [m["content"] for m in SEEN[-1]["messages"] if m["role"] == "tool"]


def main():
    global SEARCH, BALANCE
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    agent.API = f"http://127.0.0.1:{srv.server_port}"
    agent.AgentLlm.trace_dir = Path(tempfile.mkdtemp())
    real_sleep = asyncio.sleep
    agent.asyncio.sleep = lambda s, *a: real_sleep(min(s, 0.05))
    SEARCH = found
    ws = ("web_search", {"query": "a"})
    agent.MUST_OPEN = False  # tested on its own below

    out, fb = go(lambda b, n: call(ws) if n == 1 else say("Probability: 30%"))
    t = tool_msgs()[0]
    assert out == "Probability: 30%" and not fb and "fact from openai" in t and "fact from parallel" in t and "exa.example" not in t
    assert t.count("same.example") == 1 and "https://openai.example/a" in t and "metaculus" not in t
    m = SEEN[-1]["messages"]
    assert m[2]["reasoning_details"] == [{"sig": "keep"}] and m[3]["tool_call_id"] == "c0" and SEEN[0]["cache_control"]
    tr = json.loads(next(agent.AgentLlm.trace_dir.glob("*.json")).read_text(encoding="utf-8"))
    assert abs(tr["usd"] - 0.06) < 1e-9 and tr["stop"] == "done", tr
    print("ok  search, answer, cost sum, no Metaculus pages, reasoning kept")

    for down in ("native", "parallel"):  # one service down: exa stands in
        SEARCH = lambda b: found(b) if b["plugins"][0]["engine"] != down else (500, {"error": {"message": "down"}})
        go(lambda b, n: call(ws) if n == 1 else say("ok"))
        t = tool_msgs()[0]
        assert "fact from exa" in t and ("fact from parallel" in t) == (down == "native") and ("fact from openai" in t) == (down == "parallel")
    SEARCH = lambda b: found(b) if b["plugins"][0]["engine"] != "native" else say("I remember 42")  # no source given = not a search
    go(lambda b, n: call(ws) if n == 1 else say("ok"))
    assert "remember" not in tool_msgs()[0] and "fact from exa" in tool_msgs()[0]
    SEARCH = lambda b: (500, {"error": {"message": "down"}})
    out, fb = go(lambda b, n: call(ws) if n == 1 else say("ok"))
    assert out == "ok" and "Search failed" in tool_msgs()[0]
    SEARCH = found
    print("ok  search services down or answering from memory")
    out, fb = go(lambda b, n: call(("calculate", {"code": "print(6*7)"}), ("calculate", {"code": "import os"})) if n == 1 else say("ok"))
    assert tool_msgs()[0] == "42" and tool_msgs()[1].startswith("Error")
    print("ok  calculator")

    bad = [("web_search", "{broken"), ("nope", {}), ("open_page", {"url": "file:///c:/x", "looking_for": "x"}),
           ("open_page", {"url": "http://127.0.0.1:1/", "looking_for": "x"}), ("price_model", {"series": "x", "statistic": "level_at", "end": "?"})]
    out, fb = go(lambda b, n: call(*bad, ws, ws) if n == 1 else say("ok"))
    t = tool_msgs()
    assert out == "ok" and len(t) == 7 and "Not run" in t[5] and all(x.startswith(("Error", "Could not")) for x in t[:5]), t
    print("ok  broken tool calls, private addresses refused, too many calls")

    out, fb = go(lambda b, n: say("ans") if told(b) else call(("web_search", {"query": str(n)}), cost=0.05), MAX_USD=0.3)
    assert all(b["tool_choice"] == "auto" for b in SEEN)  # a change would be billed as a completely new text
    usd = json.loads(max(agent.AgentLlm.trace_dir.glob("*.json")).read_text(encoding="utf-8"))["usd"]
    assert out == "ans" and usd <= 0.3, usd
    out, fb = go(lambda b, n: say("ans") if told(b) else call(("web_search", {"query": str(n)}), cost=0), MAX_STEPS=4, MAX_USD=9)
    assert out == "ans" and len(SEEN) == 5
    out, fb = go(lambda b, n: say("ans") if told(b) else call(ws), MAX_SECONDS=50)
    assert out == "ans" and len(SEEN) == 1
    out, fb = go(lambda b, n: say("ans") if b["tool_choice"] == "none" else call(ws), MAX_STEPS=2)  # will not stop calling tools
    assert out == "ans" and len(SEEN) == 4 and "research time is over" in tool_msgs()[-1]
    print(f"ok  money (${usd:.2f} of 0.30), step and time limits")

    out, fb = go(lambda b, n: say("early") if n == 1 else say("checked"))
    assert out == "checked" and len(SEEN) == 2
    out, fb = go(lambda b, n: call(ws) if n == 1 else say("", finish="length"))
    assert out == "PLAIN" and len(SEEN) == 4 and "fact from openai" in fb[0] and fb[0].endswith("Q"), (out, len(SEEN))
    out, fb = go(lambda b, n: call(ws) if n == 1 else (500, {"error": {"message": "x"}}))
    assert out == "PLAIN" and "fact from openai" in fb[0]
    out, fb = go(lambda b, n: (200, b"not json"))
    assert out == "PLAIN" and len(SEEN) == 3
    out, fb = go(lambda b, n: (402, {"error": {"code": 402, "message": "credits"}}))
    assert out == "PLAIN" and len(SEEN) == 1
    BALANCE = 1.0
    out, fb = go(lambda b, n: say("never"))
    assert out == "PLAIN" and not SEEN
    BALANCE = 20.0
    print("ok  no research, empty answers, server errors, no credit, low balance -> plain model with the notes")

    agent.MUST_OPEN = True
    real_open, opened = agent.RUNNERS["open_page"], []

    async def page(client, args, context):
        opened.append(args["url"])
        return ("Could not read it." if "bad" in args["url"] else "official page of 2026-12-29"), 0.0
    agent.RUNNERS["open_page"] = page
    op, bad_op = ("open_page", {"url": "https://a.example", "looking_for": "x"}), ("open_page", {"url": "https://bad.example", "looking_for": "x"})
    checks = lambda: sum(m["content"] == agent.CHECK for m in SEEN[-1]["messages"])
    out, fb = go(lambda b, n: call(ws) if n == 1 else say("draft") if n == 2 else call(op) if n == 3 else say("final"))
    assert out == "final" and checks() == 1 and opened and "draft" not in str(SEEN[-1]["messages"]), out
    out, fb = go(lambda b, n: call(ws, op) if n == 1 else say("final"))
    assert out == "final" and len(SEEN) == 2 and not checks()  # page already read: no extra turn
    out, fb = go(lambda b, n: call(ws, bad_op) if n == 1 else say(f"a{n}"))
    assert out == "a3" and checks() == 1  # page could not be read: asked once, then accepted
    out, fb = go(lambda b, n: call(ws) if n == 1 else say("draft") if n == 2 else (500, {"error": {"message": "x"}}))
    assert out == "draft" and not fb  # the extra look fails: the first answer is not lost
    out, fb = go(lambda b, n: call(ws) if n == 1 else say("draft") if n == 2 else (402, {"error": {"code": 402, "message": "credits"}}))
    assert out == "draft" and not fb
    out, fb = go(lambda b, n: call(ws) if n == 1 else say("draft") if n == 2 else say("", finish="length"))
    assert out == "draft" and not fb
    out, fb = go(lambda b, n: say("ans") if told(b) else call(ws) if n == 1 else say("draft") if n == 2 else call(ws), MAX_STEPS=3)
    assert out == "ans"
    out, fb = go(lambda b, n: say("ans") if told(b) else call(ws, cost=0.05) if n == 1 else say("draft", cost=0.2), MAX_USD=0.3)
    assert out == "ans" and len(SEEN) == 3  # no money left for more research: straight to the answer
    agent.RUNNERS["open_page"], agent.MUST_OPEN = real_open, False
    assert "2027-01-01" in agent.SYSTEM.format(today="2027-01-01")
    print("ok  original page asked for once, never at the price of a lost answer")

    async def many(script, backup=None):
        global SCRIPT
        SCRIPT = script
        SEEN.clear()
        agent._shared.clear()
        llm = agent.AgentLlm(model="openrouter/anthropic/x", backup_research=backup)
        return await asyncio.gather(*(llm.invoke("Q") for _ in range(3)))
    asks = lambda b: sum(m["role"] == "user" for m in b["messages"])
    r = asyncio.run(many(lambda b, n: call(ws) if n == 1 else say("A" if asks(b) == 1 else "B")))
    assert r == ["A", "B", "B"] and len(SEEN) == 4, r  # one research, three answers
    assert SEEN[2]["messages"][:-1] == SEEN[1]["messages"] and SEEN[2]["tools"] == SEEN[1]["tools"] and SEEN[2]["session_id"] == SEEN[1]["session_id"]
    fb2 = []

    async def plain(self, p, system_prompt=None):
        fb2.append(p)
        return "PLAIN"

    async def backup():
        return "BACKUP NOTE"
    agent.GeneralLlm.invoke, keep = plain, agent.GeneralLlm.invoke
    try:
        r = asyncio.run(many(lambda b, n: call(ws) if n == 1 else say("A") if asks(b) == 1 else (500, {"error": {"message": "x"}})))
        assert r == ["A", "PLAIN", "PLAIN"] and "fact from openai" in fb2[0]
        fb2.clear()
        r = asyncio.run(many(lambda b, n: (500, {"error": {"message": "x"}}), backup))
        assert r == ["PLAIN"] * 3 and all("BACKUP NOTE" in p for p in fb2)
    finally:
        agent.GeneralLlm.invoke = keep
    print("ok  one research, several answers; failed extra answers; backup search note")

    async def two():
        global SCRIPT
        n = []

        def count(b):
            n.append(1)
            time.sleep(0.3)
            return found(b)
        globals()["SEARCH"] = count
        SCRIPT = lambda b, k: say("ok") if any(m["role"] == "tool" for m in b["messages"]) else call(ws)
        agent._shared.clear()
        r = await asyncio.gather(*(agent.AgentLlm(model=f"openrouter/{x}").invoke("same question") for x in ("anthropic/a", "openai/b")))
        assert r == ["ok", "ok"] and len(n) == 2, (r, len(n))  # 2 services, asked once
    asyncio.run(two())
    print("ok  two models share the same search")
    srv.shutdown()


if __name__ == "__main__":
    main()
