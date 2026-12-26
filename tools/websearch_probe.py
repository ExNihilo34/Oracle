#!/usr/bin/env python3
"""websearch_probe: ask each search service once and say what came back.

Usage::

    python tools/websearch_probe.py [--save FOLDER] [--searxng http://127.0.0.1:8888]

For developers, run by hand from a home connection (never in CI: CI machines sit on addresses
that search services refuse more often). It makes one search per service, with one fixed,
harmless query and under Oracle's own name (``oracle.websearch.HONEST_UA``), and prints one
line each::

    Parallel         status 200  10 results
    Exa              status 200  8 results
    Tavily           status 200  8 results
    Startpage        status 403  blocked (status 403)
    DuckDuckGo Lite  status 202  blocked (block page)
    DuckDuckGo       status 202  blocked (block page)
    Mojeek           status 403  blocked (status 403)
    Bing News        status 200  12 results
    Wikipedia        status 200  5 results

The search pages are made for browsers and may refuse a program; Oracle does not call itself
a browser to get past that. The lines after the list say which pages refused, and whether a
web search still works from this connection.

``--save FOLDER`` keeps what each service sent (``startpage.html`` and so on). No cookie is
sent and the query is fixed, so the files hold nothing personal; they are what
``tests/fixtures/web/`` should be refreshed from when a service changes its page.

The same probe runs inside Oracle for "Save a test report" (``Search.probe``). The exit code is
0 when at least one service gave results, 1 otherwise.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from oracle.config import clean_searxng_url  # noqa: E402
from oracle.websearch import LIMITED_IDS, Search  # noqa: E402


def report_lines(report: list[dict[str, Any]]) -> list[str]:
    """One line per service of ``Search.probe``."""
    width = max((len(entry["name"]) for entry in report), default=0)
    lines = []
    for entry in report:
        status = f"status {entry['status']}" if entry["status"] is not None else "no answer"
        if entry["blocked"]:
            outcome = f"blocked ({entry['error']})" if entry["error"] else "blocked"
        elif entry["error"]:
            outcome = entry["error"]
        else:
            count = entry["results"]
            outcome = f"{count} result" if count == 1 else f"{count} results"
        saved = f"  saved as {entry['saved']}" if entry["saved"] else ""
        lines.append(f"{entry['name']:<{width}}  {status:<10}  {outcome}{saved}")
    return lines


def advice(report: list[dict[str, Any]]) -> list[str]:
    """What the answers mean for a search from this connection, in a sentence or two."""
    pages = [entry for entry in report if entry["id"] not in LIMITED_IDS]
    refused = [entry["name"] for entry in pages if entry["blocked"]]
    lines = []
    if refused:
        lines.append(f"Refused Oracle's own name: {', '.join(refused)}.")
    if any(entry["results"] for entry in pages):
        lines.append("A web search works from this connection.")
    elif pages:
        lines.append("No search service answered: a search from this connection gets headlines and Wikipedia only. "
                     "Your own SearXNG (--searxng) is the way to a search that always answers.")
    return lines


async def probe(save: Path | None, searxng: str) -> list[dict[str, Any]]:
    search = Search(searxng_url=lambda: searxng)
    try:
        return await search.probe(save)
    finally:
        await search.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Ask each search service once and say what came back.")
    parser.add_argument("--save", metavar="FOLDER", type=Path, help="keep what each service sent in this folder")
    parser.add_argument("--searxng", metavar="ADDRESS", default="", help="also ask a SearXNG at this address")
    args = parser.parse_args(argv)
    searxng = clean_searxng_url(args.searxng)
    if searxng is None:
        parser.error("--searxng needs an http or https address, for example http://127.0.0.1:8888")
    report = asyncio.run(probe(args.save, searxng))
    for line in report_lines(report) + advice(report):
        print(line)
    if args.save is not None and any(entry["saved"] for entry in report):
        print(f"Saved in {args.save.resolve()}")
    return 0 if any(entry["results"] for entry in report) else 1


if __name__ == "__main__":
    raise SystemExit(main())
