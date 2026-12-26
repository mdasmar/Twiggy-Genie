"""Local evaluation harness. Never attach to an already running backend."""

import os
import socket
import threading
import time
from contextlib import contextmanager
from urllib.parse import urlsplit

import httpx
import uvicorn

from app.db import engine
from app.main import app
from app.security import verify_access_token


@contextmanager
def isolated_backend(url):
    location = urlsplit(url)
    if (location.hostname != "127.0.0.1" or location.scheme != "http"
            or not location.port or location.netloc != f"127.0.0.1:{location.port}"
            or location.path or location.query or location.fragment):
        raise ValueError("Use a free local http://127.0.0.1:PORT address")
    if not os.getenv("TEST_DATABASE_HOST") or engine.url.host != os.environ["TEST_DATABASE_HOST"]:
        raise RuntimeError("Isolated test database required")
    with socket.socket() as sock:
        sock.bind((location.hostname, location.port))
        os.environ["GENIE_MCP_URL"] = url + "/mcp"
        config = uvicorn.Config(app, log_level="warning", access_log=False)
        server = uvicorn.Server(config)
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 15
            while not server.started:
                if not thread.is_alive() or time.monotonic() > deadline:
                    raise RuntimeError("Isolated backend unavailable")
                time.sleep(0.02)
            with httpx.Client(base_url=url, trust_env=False, timeout=330) as http:
                yield http
        finally:
            server.should_exit = True
            thread.join(15)


@contextmanager
def fresh_user(http, profile):
    from tests.conftest import cleanup_owner

    response = http.post("/api/eval/token", json={"budget": 2147483647, **profile})
    response.raise_for_status()
    token = response.json()["token"]
    owner = verify_access_token(token)
    if not owner:
        raise RuntimeError("Invalid evaluation identity")
    try:
        yield owner, token
    finally:
        cleanup_owner(owner)
