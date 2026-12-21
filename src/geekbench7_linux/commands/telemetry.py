"""Inspect opt-in reporting or explicitly send a synthetic verification event."""

from __future__ import annotations

import argparse
import json

from .. import telemetry
from ..context import AppContext


def register(subparsers: argparse._SubParsersAction) -> None:
    parser = subparsers.add_parser("telemetry", help="show reporting status (no network by default)")
    parser.add_argument(
        "--test", action="store_true", help="send a synthetic log and test exception to enabled channels"
    )
    parser.set_defaults(_handler=run)


def run(ctx: AppContext) -> int:
    configured = telemetry.status()
    if not ctx.args.test:
        print(json.dumps(configured, sort_keys=True))
        return 0
    try:
        raise RuntimeError("Synthetic telemetry verification")
    except RuntimeError as exc:
        delivered = telemetry.emit("verification", "verification", exc=exc)
    print(json.dumps({"configured": configured, "accepted": delivered}, sort_keys=True))
    enabled = [key for key in delivered if configured[key + "_enabled"]]
    return 0 if enabled and all(delivered[key] for key in enabled) else 1
