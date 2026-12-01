"""HTTP API over ``DeepseekBrowserAPI`` (used by the Docker image).

    python -m chat_deepseek_api.server serve   # API on $HOST:$PORT
    python -m chat_deepseek_api.server login   # Chrome window; exits once logged in

Environment:
    DEEPSEEK_API_TOKEN  required for ``serve``, at least 32 characters; clients send
                        ``Authorization: Bearer <token>``.
    PROFILE_DIR         Chrome profile (default: the library default).
    HOST, PORT          default 127.0.0.1 and 8787.
    HEADLESS            "0" shows the window (e.g. on Xvfb); default "1".
    LOGIN_TIMEOUT       seconds to wait for a login in the window (default 300 for
                        serve, 900 for login).
    CHROME_ARGS         extra Chrome flags, shell-style (``--no-sandbox ...``).
    MAX_UPLOAD_MB       request size limit, files included (default 20).

Endpoints (all but /health need the token):
    GET    /health
    POST   /chat         JSON or multipart: message, chat_id?, think?, search?,
                         stream?, and (multipart only) one or more ``file`` parts.
                         Without chat_id a new chat is started.
    GET    /chats?limit=N
    DELETE /chats/{id}
"""

import asyncio
import hmac
import json
import os
import re
import shlex
import sys
import tempfile
import traceback
from pathlib import Path

from aiohttp import web

from chat_deepseek_api.stream_parser import THINKING

CHAT_ID_RE = re.compile(r"^[0-9a-fA-F-]{36}$")
TRUE, FALSE = ("1", "true", "yes", "on"), ("0", "false", "no", "off")


class BadRequest(Exception):
    """Client error; its message is safe to return."""


def parse_bool(value, name):
    """None stays None (keep the UI's choice); accepts JSON bools and form strings."""
    if value is None or isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in TRUE:
        return True
    if text in FALSE:
        return False
    raise BadRequest(f"{name} must be true or false")


def parse_chat_id(value):
    if value in (None, ""):
        return None
    if not CHAT_ID_RE.match(str(value)):
        raise BadRequest("chat_id must be a chat UUID")
    return str(value)


def safe_filename(name):
    """Base name only (no folders, no odd characters); the extension is kept
    because the web's file picker filters by it."""
    base = str(name or "").replace("\\", "/").split("/")[-1]
    base = re.sub(r"[^\w.\- ]", "_", base).strip(" .")[:100]
    return base or "file"


def authorized(request):
    expected = ("Bearer " + request.app["token"]).encode()
    return hmac.compare_digest(request.headers.get("Authorization", "").encode(), expected)


@web.middleware
async def guard(request, handler):
    if request.path != "/health" and not authorized(request):
        return web.json_response({"error": "unauthorized"}, status=401)
    try:
        return await handler(request)
    except web.HTTPException:
        raise
    except BadRequest as e:
        return web.json_response({"error": str(e)}, status=400)
    except Exception as e:
        traceback.print_exc()
        # No internal details to the client.
        return web.json_response({"error": type(e).__name__}, status=502)


async def read_chat_request(request, tmpdir):
    """Return (options dict, list of saved file paths)."""
    files = []
    if request.content_type == "multipart/form-data":
        try:
            form = await request.post()
        except UnicodeDecodeError:
            # e.g. curl on Windows sends non-ASCII arguments in the console code page.
            raise BadRequest("form fields must be UTF-8") from None
        data = {}
        for key, value in form.items():
            if isinstance(value, web.FileField):
                if key != "file":
                    raise BadRequest("files go in 'file' fields")
                folder = Path(tmpdir) / str(len(files))
                folder.mkdir()
                path = folder / safe_filename(value.filename)
                path.write_bytes(value.file.read())
                files.append(path)
            else:
                data[key] = value
    else:
        try:
            data = await request.json()
        except json.JSONDecodeError:
            raise BadRequest("body must be JSON or multipart/form-data") from None
        if not isinstance(data, dict):
            raise BadRequest("body must be a JSON object")

    message = data.get("message")
    if not isinstance(message, str) or not message.strip():
        raise BadRequest("message is required")
    return {
        "message": message,
        "chat_id": parse_chat_id(data.get("chat_id")),
        "think": parse_bool(data.get("think"), "think"),
        "search": parse_bool(data.get("search"), "search"),
        "stream": parse_bool(data.get("stream"), "stream") or False,
    }, files


async def handle_chat(request):
    api, lock = request.app["api"], request.app["lock"]
    with tempfile.TemporaryDirectory(prefix="ds-upload-") as tmpdir:
        opts, files = await read_chat_request(request, tmpdir)
        async with lock:  # one chat at a time: there is a single browser tab
            if opts["chat_id"] is None:
                await api.new_chat()
            pieces = api.chat(
                opts["message"], id=opts["chat_id"], thinking_enabled=opts["think"],
                search_enabled=opts["search"], files=files or None,
            )
            if not opts["stream"]:
                parts = {"thinking": [], "text": []}
                async for piece in pieces:
                    delta = piece.choices[0].delta
                    parts["thinking" if delta.type == THINKING else "text"].append(delta.content)
                return web.json_response({
                    "chat_id": api.chat_id,
                    "thinking": "".join(parts["thinking"]),
                    "text": "".join(parts["text"]),
                })

            resp = web.StreamResponse(headers={"Content-Type": "application/x-ndjson"})
            await resp.prepare(request)
            client_gone = False

            async def send(obj):
                nonlocal client_gone
                if client_gone:
                    return
                try:
                    await resp.write((json.dumps(obj, ensure_ascii=False) + "\n").encode())
                except (ConnectionResetError, ConnectionError):
                    client_gone = True

            try:
                async for piece in pieces:
                    # Keep reading after a disconnect so the next chat starts clean.
                    delta = piece.choices[0].delta
                    await send({"type": "thinking" if delta.type == THINKING else "text",
                                "content": delta.content})
                await send({"type": "done", "chat_id": api.chat_id})
            except Exception as e:
                traceback.print_exc()
                await send({"type": "error", "error": type(e).__name__})
            if not client_gone:
                await resp.write_eof()
            return resp


async def handle_list_chats(request):
    limit = request.query.get("limit")
    if limit is not None and not (limit.isdigit() and int(limit) > 0):
        raise BadRequest("limit must be a positive integer")
    async with request.app["lock"]:
        chats = await request.app["api"].list_chats(int(limit) if limit else None)
    return web.json_response({"chats": chats})


async def handle_delete_chat(request):
    chat_id = parse_chat_id(request.match_info["chat_id"])
    async with request.app["lock"]:
        await request.app["api"].delete_chat(chat_id)
    return web.json_response({"deleted": chat_id})


async def handle_health(request):
    return web.json_response({"ok": True})


def build_app(api, token, max_upload_mb=20):
    if len(token or "") < 32:
        raise SystemExit("DEEPSEEK_API_TOKEN must have at least 32 characters")
    app = web.Application(middlewares=[guard], client_max_size=max_upload_mb * 1024 * 1024)
    app["api"], app["token"], app["lock"] = api, token, asyncio.Lock()
    app.add_routes([
        web.get("/health", handle_health),
        web.post("/chat", handle_chat),
        web.get("/chats", handle_list_chats),
        web.delete("/chats/{chat_id}", handle_delete_chat),
    ])
    return app


def main(argv):
    from chat_deepseek_api.browser_api import DeepseekBrowserAPI

    command = argv[0] if argv else "serve"
    profile = os.environ.get("PROFILE_DIR") or None
    chrome_args = shlex.split(os.environ.get("CHROME_ARGS", ""))

    if command == "login":
        # Same CDP Chrome as serve: it waits for the chat box and then closes
        # Chrome cleanly so the cookies are saved. In Docker, the plain Chrome
        # of open_login_window() showed "Network Error" at login; this one worked
        # (MFA code included).
        async def login():
            async with DeepseekBrowserAPI(
                profile_dir=profile, headless=False, extra_args=chrome_args,
                login_timeout=float(os.environ.get("LOGIN_TIMEOUT", "900")),
            ):
                print("Logged in; profile saved.", flush=True)

        asyncio.run(login())
        return
    if command != "serve":
        raise SystemExit("usage: python -m chat_deepseek_api.server [serve|login]")

    app = build_app(None, os.environ.get("DEEPSEEK_API_TOKEN"),
                    int(os.environ.get("MAX_UPLOAD_MB", "20")))

    async def browser(app):
        # Closed on SIGTERM / Ctrl+C, so Chrome writes the renewed cookies.
        async with DeepseekBrowserAPI(
            profile_dir=profile,
            headless=os.environ.get("HEADLESS", "1") != "0",
            login_timeout=float(os.environ.get("LOGIN_TIMEOUT", "300")),
            extra_args=chrome_args,
        ) as api:
            app["api"] = api
            print("DeepSeek browser ready.", flush=True)
            yield

    app.cleanup_ctx.append(browser)
    web.run_app(app, host=os.environ.get("HOST", "127.0.0.1"),
                port=int(os.environ.get("PORT", "8787")))


if __name__ == "__main__":
    main(sys.argv[1:])
