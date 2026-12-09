"""Write web/mm01-poc.html: the standalone, install-free PoC page.

Usage: python scripts/build_web.py [--check]
"""

from __future__ import annotations

import sys
from pathlib import Path

from mm01_agent.webpage import render_page

OUT = Path(__file__).resolve().parent.parent / "web" / "mm01-poc.html"


def main() -> int:
    content = render_page(server=False)
    if "--check" in sys.argv:
        if not OUT.exists() or OUT.read_text(encoding="utf-8") != content:
            print(f"{OUT} is out of date; run python scripts/build_web.py", file=sys.stderr)
            return 1
        return 0
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(content, encoding="utf-8")
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
