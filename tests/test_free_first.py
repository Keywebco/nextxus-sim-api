"""Free-first chain tests (Roger via Pontus, Dec 10 2026). No network, no real keys.
Run: python -m pytest tests -q"""
import asyncio
import importlib
import os
import sys

import httpx

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

KEYS = {"OPENROUTER_API_KEY": "dummy-or", "MIMO_API_KEY": "dummy-mimo", "DEEPSEEK_API_KEY": "dummy-ds", "GEMINI_API_KEY": "dummy-gem"}
ALL = ["OPENROUTER_API_KEY", "MIMO_API_KEY", "DEEPSEEK_API_KEY", "GEMINI_API_KEY", "XAI_API_KEY", "DEEPAI_API_KEY"]  # the last two must be ignored


def load(env):
    for k in ALL:
        os.environ.pop(k, None)
    os.environ.update(env)
    import main
    return importlib.reload(main)


class Resp:
    def __init__(self, status=200, content="ok"):
        self.status_code = status
        self._content = content

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError("err", request=httpx.Request("POST", "http://x"), response=self)

    def json(self):
        return {"choices": [{"message": {"content": self._content}}]}


def fake_client(behavior, calls):
    class C:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *e):
            return False

        async def post(self, url, headers=None, json=None, **kw):
            name = "openrouter" if "openrouter" in url else "mimo" if "xiaomimimo" in url else "deepseek" if "deepseek" in url else "gemini"
            calls.append({"name": name, "headers": headers, "json": json})
            b = behavior.get(name, "ok")
            if isinstance(b, int):
                return Resp(b)
            return Resp(200, "" if b == "empty" else f"answer from {name}")
    return C


def ask(m, behavior, **kw):
    calls = []
    m.httpx.AsyncClient = fake_client(behavior, calls)
    out = asyncio.run(m.call_llm("sys", "hello", **kw))
    return out, [c["name"] for c in calls], calls


def test_order_and_request_shape():
    m = load(KEYS)
    out, names, calls = ask(m, {})
    assert out == "answer from openrouter" and names == ["openrouter"]
    assert calls[0]["json"]["model"] == "openrouter/free"
    assert calls[0]["json"]["reasoning"] == {"enabled": False}
    assert calls[0]["headers"]["HTTP-Referer"] == "https://next-xus.net"


def test_hard_task_keeps_openrouter_last_and_deepseek_in_place():
    m = load(KEYS)
    out, names, _ = ask(m, {}, difficulty="hard")
    assert names == ["mimo"]
    assert [p["name"] for p in m.order_providers([p for p in m.LLM_PROVIDERS if p["api_key"]], True)] == ["mimo", "deepseek", "gemini", "openrouter"]
    ds = [p for p in m.LLM_PROVIDERS if p["name"] == "deepseek"][0]
    assert ds["model"] == "deepseek-chat" and ds["api_key"] == "dummy-ds"
    assert m.task_is_hard("s", "u", 4000) and not m.task_is_hard("s", "u", 512)


def test_openrouter_429_402_5xx_and_empty_fall_through_never_closed():
    for b in (429, 402, 403, 503, "empty"):
        m = load(KEYS)
        out, names, _ = ask(m, {"openrouter": b})
        assert out == "answer from mimo" and names == ["openrouter", "mimo"], b
    m = load(KEYS)
    out, names, _ = ask(m, {"openrouter": 429, "mimo": 500, "deepseek": 402})
    assert out == "answer from gemini" and names == ["openrouter", "mimo", "deepseek", "gemini"]


def test_grok_and_deepai_are_gone_even_if_their_keys_are_set():
    m = load({**KEYS, "XAI_API_KEY": "dummy-xai", "DEEPAI_API_KEY": "dummy-deepai"})
    assert [p["name"] for p in m.LLM_PROVIDERS] == ["openrouter", "mimo", "deepseek", "gemini"]
    out, names, calls = ask(m, {"openrouter": 500, "mimo": 500, "deepseek": 500, "gemini": 500})
    assert names == ["openrouter", "mimo", "deepseek", "gemini"]
    assert out.startswith("[SIM Backend: LLM call failed")
    assert not any("x.ai" in str(c) or "deepai" in str(c).lower() for c in calls)
