"""Self-check of the HTTP API with a fake browser client (no Chrome needed).

Run: .venv\\Scripts\\python tests\\test_server.py
"""

import asyncio
import json
from pathlib import Path

import aiohttp
from aiohttp.test_utils import TestClient, TestServer

from chat_deepseek_api.model import MessageData
from chat_deepseek_api.server import build_app, parse_bool, safe_filename

TOKEN = "t" * 32
AUTH = {"Authorization": f"Bearer {TOKEN}"}
CHAT_ID = "12345678-1234-1234-1234-123456789abc"


def piece(kind, text):
    return MessageData.model_validate(
        {"choices": [{"index": 0, "delta": {"content": text, "type": kind}}]}
    )


class FakeAPI:
    def __init__(self):
        self.chat_id = None
        self.calls = []

    async def new_chat(self):
        self.chat_id = None

    async def chat(self, message, id=None, thinking_enabled=None, search_enabled=None,
                   files=None):
        # Files must exist while the chat runs.
        names = [Path(f).name for f in files or []]
        assert all(Path(f).is_file() for f in files or [])
        self.calls.append((message, id, thinking_enabled, search_enabled, names))
        self.chat_id = id or CHAT_ID
        yield piece("thinking", "hmm")
        yield piece("text", "Hola")
        yield piece("text", "!")

    async def list_chats(self, limit=None):
        return [{"id": CHAT_ID, "title": "x"}][:limit]

    async def delete_chat(self, chat_id):
        self.calls.append(("delete", chat_id))


async def run():
    api = FakeAPI()
    async with TestClient(TestServer(build_app(api, TOKEN, max_upload_mb=1))) as c:
        assert (await c.get("/health")).status == 200
        assert (await c.post("/chat", json={"message": "hi"})).status == 401
        bad = {"Authorization": "Bearer " + "x" * 32}
        assert (await c.get("/chats", headers=bad)).status == 401

        r = await c.post("/chat", json={"message": "hi", "think": True}, headers=AUTH)
        assert await r.json() == {"chat_id": CHAT_ID, "thinking": "hmm", "text": "Hola!"}
        assert api.calls[-1] == ("hi", None, True, None, [])

        for body in ({}, {"message": " "}, {"message": "x", "chat_id": "../x"},
                     {"message": "x", "think": "maybe"}, ["x"]):
            r = await c.post("/chat", json=body, headers=AUTH)
            assert r.status == 400, (body, r.status)

        form = aiohttp.FormData()
        form.add_field("message", "describe")
        form.add_field("chat_id", CHAT_ID)
        form.add_field("search", "false")
        form.add_field("stream", "1")
        form.add_field("file", b"png", filename="photo.png")
        form.add_field("file", b"pdf", filename="doc.pdf")
        r = await c.post("/chat", data=form, headers=AUTH)
        lines = [json.loads(l) for l in (await r.text()).splitlines()]
        assert lines[0] == {"type": "thinking", "content": "hmm"}
        assert lines[-1] == {"type": "done", "chat_id": CHAT_ID}
        assert api.calls[-1] == ("describe", CHAT_ID, None, False, ["photo.png", "doc.pdf"])

        # Like curl.exe on Windows: a text field in the console code page.
        latin1 = (b'--B\r\nContent-Disposition: form-data; name="message"\r\n\r\n'
                  + "qu\xe9".encode("cp1252") + b"\r\n--B--\r\n")
        r = await c.post("/chat", data=latin1, headers={
            **AUTH, "Content-Type": "multipart/form-data; boundary=B"})
        assert (await r.json()) == {"error": "form fields must be UTF-8"}, await r.text()

        big = aiohttp.FormData()
        big.add_field("message", "x")
        big.add_field("file", b"0" * (2 * 1024 * 1024), filename="big.png")
        assert (await c.post("/chat", data=big, headers=AUTH)).status == 413

        r = await c.get("/chats?limit=1", headers=AUTH)
        assert (await r.json())["chats"][0]["id"] == CHAT_ID
        assert (await c.get("/chats?limit=-1", headers=AUTH)).status == 400
        assert (await c.delete(f"/chats/{CHAT_ID}", headers=AUTH)).status == 200
        assert api.calls[-1] == ("delete", CHAT_ID)
        assert (await c.delete("/chats/nope", headers=AUTH)).status == 400


if __name__ == "__main__":
    assert safe_filename("../../etc/passwd") == "passwd"
    assert safe_filename("C:\\x\\..") == "file"
    assert safe_filename("a<b>.png") == "a_b_.png"
    assert parse_bool("TRUE", "x") is True and parse_bool(None, "x") is None
    try:
        build_app(None, "short")
        raise AssertionError("short token accepted")
    except SystemExit:
        pass
    asyncio.run(run())
    print("ok")
