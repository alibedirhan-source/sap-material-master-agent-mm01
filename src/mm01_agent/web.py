"""Local web UI: ``mm01-web`` starts a server on 127.0.0.1 and opens the browser.

Standard library only (no extra dependencies). Same PoC defaults as the CLI:
offline guided conversation and in-memory SAP.

The agent asks for confirmation synchronously, in the middle of a tool call.
To turn that into a browser round-trip, each chat session runs the agent in a
worker thread; when it needs confirmation it posts a ``confirm`` event and
waits until the browser answers through ``/api/confirm``.
"""

from __future__ import annotations

import argparse
import json
import logging
import queue
import threading
import uuid
import webbrowser
from dataclasses import asdict
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from .agent import MaterialAgent
from .config import ConfigError, build_llm, build_sap_client
from .milestones import MILESTONES
from .sap_client import InMemoryProductClient
from .webpage import render_page

logger = logging.getLogger("mm01_agent.web")

CONFIRM_TIMEOUT_SECONDS = 600
TURN_TIMEOUT_SECONDS = 300


class WebSession:
    """One browser chat = one agent session."""

    def __init__(self, *, live_sap: bool = False):
        self.id = uuid.uuid4().hex
        self.sap = build_sap_client(live=live_sap)
        self.agent = MaterialAgent(build_llm(), self.sap, self._confirm)
        self._events: queue.Queue[dict[str, Any]] = queue.Queue()
        self._answers: queue.Queue[bool] = queue.Queue()
        self._busy = threading.Lock()
        self._waiting_confirm = False

    # Called from the agent's worker thread.
    def _confirm(self, summary: str, language: str) -> bool:
        self._waiting_confirm = True
        self._events.put({"type": "confirm", "summary": summary, "language": language})
        try:
            return self._answers.get(timeout=CONFIRM_TIMEOUT_SECONDS)
        except queue.Empty:
            return False
        finally:
            self._waiting_confirm = False

    def _run_turn(self, text: str) -> None:
        try:
            reply = self.agent.send(text)
            self._events.put({"type": "reply", "text": reply})
        except Exception as exc:  # report instead of leaving the browser hanging
            logger.exception("Agent turn failed")
            self._events.put({"type": "error", "text": str(exc)})

    def _next_event(self) -> dict[str, Any]:
        try:
            event = self._events.get(timeout=TURN_TIMEOUT_SECONDS)
        except queue.Empty:
            event = {"type": "error", "text": "timeout"}
        if event["type"] != "confirm" and self._busy.locked():
            self._busy.release()
        return {**event, **self.state()}

    def send(self, text: str) -> dict[str, Any]:
        if not self._busy.acquire(blocking=False):
            return {"type": "error", "text": "busy", **self.state()}
        threading.Thread(target=self._run_turn, args=(text,), daemon=True).start()
        return self._next_event()

    def answer(self, approved: bool) -> dict[str, Any]:
        if not self._waiting_confirm:
            return {"type": "error", "text": "no confirmation pending", **self.state()}
        self._answers.put(approved)
        return self._next_event()

    def state(self) -> dict[str, Any]:
        tracker = self.agent.tracker
        milestones = [{"id": m, "status": tracker.status(m),
                       "label": MILESTONES[m][0]} for m in MILESTONES]
        materials = []
        if isinstance(self.sap, InMemoryProductClient):
            materials = [p.to_dict() for p in self.sap.products]
        return {
            "session_id": self.id,
            "language": self.agent.language,
            "milestones": milestones,
            "events": [{**asdict(e), "at": e.at} for e in tracker.events],
            "materials": materials,
            "created_material": self.agent.created_material,
            # Fields collected so far (the offline guided backend keeps them).
            "draft": dict(getattr(self.agent.llm, "draft", {}) or {}),
            "live_sap": not isinstance(self.sap, InMemoryProductClient),
            "outcome": self.agent.outcome,
        }

    def close(self) -> None:
        if self._waiting_confirm:
            self._answers.put(False)
        self.agent.finish()


class SessionStore:
    def __init__(self, *, live_sap: bool = False):
        self.live_sap = live_sap
        self._sessions: dict[str, WebSession] = {}
        self._lock = threading.Lock()

    def new(self) -> WebSession:
        session = WebSession(live_sap=self.live_sap)
        with self._lock:
            self._sessions[session.id] = session
        return session

    def get(self, session_id: str) -> WebSession | None:
        with self._lock:
            return self._sessions.get(session_id)

    def close(self, session_id: str) -> None:
        with self._lock:
            session = self._sessions.pop(session_id, None)
        if session:
            session.close()


def make_handler(store: SessionStore) -> type[BaseHTTPRequestHandler]:
    page = render_page(server=True).encode("utf-8")

    class Handler(BaseHTTPRequestHandler):
        server_version = "mm01-web"

        def log_message(self, fmt: str, *args: Any) -> None:  # keep the terminal quiet
            logger.debug(fmt, *args)

        def _send(self, status: int, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, data: dict[str, Any], status: int = HTTPStatus.OK) -> None:
            self._send(status, json.dumps(data, ensure_ascii=False).encode(), "application/json")

        def do_GET(self) -> None:
            if self.path in ("/", "/index.html"):
                self._send(HTTPStatus.OK, page, "text/html; charset=utf-8")
            else:
                self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
            except json.JSONDecodeError:
                return self._json({"error": "invalid json"}, HTTPStatus.BAD_REQUEST)

            if self.path == "/api/session":
                if body.get("previous"):
                    store.close(body["previous"])
                try:
                    session = store.new()
                except ConfigError as exc:
                    return self._json({"error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)
                return self._json({"type": "session", **session.state()})

            session = store.get(str(body.get("session_id", "")))
            if session is None:
                return self._json({"error": "unknown session"}, HTTPStatus.NOT_FOUND)
            if self.path == "/api/message":
                text = str(body.get("text", "")).strip()
                if not text:
                    return self._json({"error": "empty message"}, HTTPStatus.BAD_REQUEST)
                return self._json(session.send(text[:2000]))
            if self.path == "/api/confirm":
                return self._json(session.answer(bool(body.get("approved"))))
            return self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)

    return Handler


def serve(host: str = "127.0.0.1", port: int = 8765, *, live_sap: bool = False) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((host, port), make_handler(SessionStore(live_sap=live_sap)))
    server.daemon_threads = True
    return server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="MM01 agent web UI (PoC)")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true", help="do not open the browser")
    parser.add_argument("--live-sap", action="store_true",
                        help="UNDER DEVELOPMENT: use a real S/4HANA instead of the demo SAP")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("mm01_agent.milestones").propagate = False  # shown in the page instead

    server = serve(port=args.port, live_sap=args.live_sap)
    url = f"http://127.0.0.1:{server.server_address[1]}"
    print(f"MM01 agent web arayüzü: {url}   (durdurmak için Ctrl+C)")
    if not args.no_browser:
        threading.Timer(0.5, webbrowser.open, args=(url,)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
