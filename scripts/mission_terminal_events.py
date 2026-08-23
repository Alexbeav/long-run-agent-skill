#!/usr/bin/env python3
"""Durable, idempotent terminal-event outbox for long-run agent handoffs."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import pathlib
import sys
import uuid
from typing import Any

from mission_harness_lock import atomic_write_text, file_lock


SCHEMA = "terminal_events.v1"


def now() -> str:
    return dt.datetime.now(tz=dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def store_path(root: str) -> pathlib.Path:
    path = pathlib.Path(root).expanduser().resolve() / ".agent" / "terminal_events.json"
    if not path.parent.is_dir():
        raise RuntimeError(f"mission harness is not initialized: {path.parent}")
    return path


def load(path: pathlib.Path) -> dict[str, Any]:
    if not path.exists():
        return {"schema_version": SCHEMA, "events": []}
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema_version") != SCHEMA or not isinstance(data.get("events"), list):
        raise RuntimeError(f"invalid terminal event store: {path}")
    return data


def update(path: pathlib.Path, operation: Any) -> Any:
    with file_lock(path):
        data = load(path)
        result = operation(data["events"])
        atomic_write_text(path, json.dumps(data, indent=2, sort_keys=True) + "\n")
        return result


def cmd_emit(args: argparse.Namespace) -> int:
    path = store_path(args.root)
    key = args.idempotency_key or f"{args.run_id}:{args.kind}"

    def operation(events: list[dict[str, Any]]) -> tuple[dict[str, Any], bool]:
        existing = next((event for event in events if event["idempotency_key"] == key), None)
        if existing:
            return existing, False
        event = {
            "event_id": args.event_id or f"terminal_{uuid.uuid4().hex}",
            "idempotency_key": key,
            "run_id": args.run_id,
            "kind": args.kind,
            "summary": args.summary,
            "artifacts": args.artifact or [],
            "delivery_state": "pending",
            "delivery_attempts": 0,
            "created_at": now(),
            "last_attempt_at": "",
            "acknowledged_at": "",
            "acknowledged_by": "",
        }
        events.append(event)
        return event, True

    event, created = update(path, operation)
    print(json.dumps({"created": created, "event": event}, sort_keys=True))
    return 0


def cmd_pending(args: argparse.Namespace) -> int:
    events = [event for event in load(store_path(args.root))["events"] if event["delivery_state"] != "acknowledged"]
    print(json.dumps({"events": events, "pending_count": len(events)}, sort_keys=True))
    return 0


def find(events: list[dict[str, Any]], event_id: str) -> dict[str, Any]:
    event = next((item for item in events if item["event_id"] == event_id), None)
    if event is None:
        raise RuntimeError(f"unknown terminal event: {event_id}")
    return event


def cmd_forward(args: argparse.Namespace) -> int:
    def operation(events: list[dict[str, Any]]) -> dict[str, Any]:
        event = find(events, args.event_id)
        if event["delivery_state"] == "acknowledged":
            return event
        event["delivery_attempts"] += 1
        event["last_attempt_at"] = now()
        event["delivery_state"] = "awaiting_ack"
        return event

    event = update(store_path(args.root), operation)
    print(json.dumps({"already_acknowledged": event["delivery_state"] == "acknowledged", "event": event}, sort_keys=True))
    return 0


def cmd_ack(args: argparse.Namespace) -> int:
    def operation(events: list[dict[str, Any]]) -> dict[str, Any]:
        event = find(events, args.event_id)
        if event["delivery_state"] != "acknowledged":
            event["delivery_state"] = "acknowledged"
            event["acknowledged_at"] = now()
            event["acknowledged_by"] = args.by
        return event

    event = update(store_path(args.root), operation)
    print(json.dumps({"event": event}, sort_keys=True))
    return 0


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description=__doc__)
    root.add_argument("--root", default=".")
    commands = root.add_subparsers(dest="command", required=True)
    emit = commands.add_parser("emit")
    emit.add_argument("--run-id", required=True)
    emit.add_argument("--kind", required=True, choices=["completed", "blocked", "question"])
    emit.add_argument("--summary", required=True)
    emit.add_argument("--artifact", action="append")
    emit.add_argument("--event-id")
    emit.add_argument("--idempotency-key")
    emit.set_defaults(func=cmd_emit)
    pending = commands.add_parser("pending")
    pending.set_defaults(func=cmd_pending)
    forward = commands.add_parser("forward")
    forward.add_argument("--event-id", required=True)
    forward.set_defaults(func=cmd_forward)
    ack = commands.add_parser("ack")
    ack.add_argument("--event-id", required=True)
    ack.add_argument("--by", required=True)
    ack.set_defaults(func=cmd_ack)
    return root


def main() -> int:
    args = parser().parse_args()
    try:
        return args.func(args)
    except (OSError, RuntimeError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
