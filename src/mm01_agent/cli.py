"""Terminal chat: ``mm01-agent``.

PoC defaults: offline guided conversation + in-memory SAP, no network.
``--live-sap`` and ``LLM_PROVIDER=anthropic|sap_ai_hub`` switch on the real
connections, which are UNDER DEVELOPMENT.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys

from .agent import MaterialAgent
from .config import ConfigError, build_llm, build_sap_client
from .i18n import YES, t


class JsonMilestoneHandler(logging.Handler):
    """Writes milestone events as JSON lines, for log shipping."""

    def __init__(self, stream):
        super().__init__()
        self.stream = stream

    def emit(self, record: logging.LogRecord) -> None:
        data = getattr(record, "milestone", None)
        if data:
            self.stream.write(json.dumps(data, ensure_ascii=False) + "\n")
            self.stream.flush()


def terminal_confirm(summary: str, language: str) -> bool:
    print("\n" + summary)
    answer = input(t("confirm_question", language) + " ").strip().lower()
    return answer in YES


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="SAP material master (MM01) agent")
    parser.add_argument("--live-sap", action="store_true",
                        help="UNDER DEVELOPMENT: connect to a real S/4HANA via API_PRODUCT_SRV "
                             "instead of the in-memory demo SAP")
    parser.add_argument("--milestone-log", metavar="FILE",
                        help="append milestone events as JSON lines to FILE")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING,
                        stream=sys.stderr,
                        format="%(levelname)s %(name)s: %(message)s")
    milestone_logger = logging.getLogger("mm01_agent.milestones")
    if not args.verbose:
        milestone_logger.propagate = False  # keep the chat clean; use --milestone-log or -v
    if args.milestone_log:
        handler = JsonMilestoneHandler(open(args.milestone_log, "a", encoding="utf-8"))  # noqa: SIM115
        milestone_logger.addHandler(handler)
        milestone_logger.setLevel(logging.INFO)

    try:
        llm = build_llm()
        sap = build_sap_client(live=args.live_sap)
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2

    agent = MaterialAgent(llm, sap, terminal_confirm)
    print("MM01 agent (PoC). Türkçe ya da English yazabilirsiniz. Çıkış / quit: Ctrl+D")
    if not args.live_sap:
        print("(PoC: demo SAP with sample data, nothing is written to a real system)")
    try:
        while True:
            try:
                text = input("\n> ").strip()
            except EOFError:
                break
            if text.lower() in {"quit", "exit", "çıkış", "cikis"}:
                break
            if text:
                print("\n" + agent.send(text))
    except KeyboardInterrupt:
        pass
    finally:
        agent.finish()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
