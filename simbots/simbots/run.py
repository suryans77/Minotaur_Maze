"""Bot runner: play games to completion and report catch rates (SRS FR-M-06, 6.2 step 6).

    python -m simbots.run --url ws://localhost:8090/ws --games-per-style 25
    python -m simbots.run --url ws://frontend:8080/ws --games-per-style 1 --require-complete

Prints one line per game and a table per style, then the whole summary as one
JSON line. With ``--require-complete`` (the pipeline's integration test), the
exit status is 1 unless every game reached ``end`` and closed normally.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections import Counter
from collections.abc import Sequence

from simbots.bots import PURPOSEFUL, STYLES
from simbots.client import GAME_TIMEOUT_SECONDS, GameResult, play


def summarise(results: Sequence[GameResult]) -> dict:
    per_style = {}
    for style in sorted({r.style for r in results}, key=STYLES.index):
        mine = [r for r in results if r.style == style]
        counts = Counter(r.result or "incomplete" for r in mine)
        finished = [r for r in mine if r.result in ("escaped", "caught", "timeout")]
        per_style[style] = {
            "kind": "purposeful" if style in PURPOSEFUL else "aimless",
            "games": len(mine),
            "complete": sum(r.complete for r in mine),
            **{k: counts.get(k, 0) for k in ("escaped", "caught", "timeout", "abandoned", "incomplete")},
            "catch_rate": round(counts.get("caught", 0) / len(finished), 3) if finished else None,
            "escape_rate": round(counts.get("escaped", 0) / len(finished), 3) if finished else None,
            "mean_duration_s": round(sum(r.duration_s for r in finished) / len(finished), 2) if finished else None,
        }
    return {
        "games": len(results),
        "complete": sum(r.complete for r in results),
        "styles": per_style,
    }


def print_table(summary: dict) -> None:
    header = f"{'style':<14} {'kind':<11} {'games':>5} {'esc':>4} {'caught':>6} {'t/o':>4} {'catch%':>7} {'mean s':>7}"
    print(header)
    print("-" * len(header))
    for style, s in summary["styles"].items():
        catch = "-" if s["catch_rate"] is None else f"{100 * s['catch_rate']:.0f}"
        mean = "-" if s["mean_duration_s"] is None else f"{s['mean_duration_s']:.1f}"
        print(
            f"{style:<14} {s['kind']:<11} {s['games']:>5} {s['escaped']:>4} {s['caught']:>6} "
            f"{s['timeout']:>4} {catch:>7} {mean:>7}"
        )


async def run(url: str, styles: Sequence[str], games: int, concurrency: int, timeout: float, seed: int) -> list:
    gate = asyncio.Semaphore(concurrency)
    jobs = [(style, seed + i * len(STYLES) + STYLES.index(style)) for i in range(games) for style in styles]

    async def one(style: str, game_seed: int) -> GameResult:
        async with gate:
            result = await play(url, style, game_seed, timeout)
        status = result.result if result.complete else f"INCOMPLETE ({result.error or result.close_code})"
        print(f"{style:<14} {status:<24} ticks={result.ticks:<4} wall={result.wall_seconds}s", flush=True)
        return result

    return await asyncio.gather(*(one(style, s) for style, s in jobs))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", default="ws://localhost:8090/ws", help="the game WebSocket URL")
    parser.add_argument("--styles", default=",".join(STYLES), help="comma-separated bot styles")
    parser.add_argument("--games-per-style", type=int, default=1)
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--timeout", type=float, default=GAME_TIMEOUT_SECONDS, help="seconds per game")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--require-complete", action="store_true", help="exit 1 unless every game completes")
    args = parser.parse_args(argv)
    styles = [s.strip() for s in args.styles.split(",") if s.strip()]
    unknown = set(styles) - set(STYLES)
    if unknown:
        parser.error(f"unknown styles {sorted(unknown)}; choose from {list(STYLES)}")

    results = asyncio.run(run(args.url, styles, args.games_per_style, args.concurrency, args.timeout, args.seed))
    summary = summarise(results)
    print()
    print_table(summary)
    print(json.dumps(summary, separators=(",", ":")))
    if args.require_complete and summary["complete"] != summary["games"]:
        print(f"FAILED: {summary['games'] - summary['complete']} game(s) did not complete", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
