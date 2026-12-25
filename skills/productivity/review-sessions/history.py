#!/usr/bin/env python3
"""Read locally stored Copilot conversations without modifying them."""

import argparse
import datetime as dt
import json
import os
from pathlib import Path
import sys


UTC = dt.timezone.utc


def timestamp(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return dt.datetime.fromtimestamp(value / 1000, UTC)
    if isinstance(value, str):
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise ValueError("timestamp has no timezone")
        return parsed.astimezone(UTC)
    raise ValueError("missing or unsupported timestamp")


def roots():
    home = Path.home()
    if sys.platform == "darwin":
        code = home / "Library/Application Support"
    elif sys.platform == "win32":
        code = Path(os.environ.get("APPDATA", home / "AppData/Roaming"))
    else:
        code = Path(os.environ.get("XDG_CONFIG_HOME", home / ".config"))
    result = [("cli", home / ".copilot/session-state")]
    for name in ("Code", "Code - Insiders"):
        user = code / name / "User"
        result.extend([
            ("vscode-workspace", user / "workspaceStorage"),
            ("vscode-empty", user / "globalStorage/emptyWindowChatSessions"),
            ("vscode-transferred", user / "globalStorage/transferredChatSessions"),
        ])
    return result


def entries(directory, issues):
    try:
        with os.scandir(directory) as iterator:
            return list(iterator)
    except FileNotFoundError:
        return []
    except OSError as error:
        issues.append({"path": str(directory), "issue": f"{type(error).__name__}: {error}"})
        return []


def candidates(source_roots, issues):
    for source, root in source_roots:
        if source == "cli":
            for entry in entries(root, issues):
                if entry.is_dir(follow_symlinks=False):
                    path = Path(entry.path) / "events.jsonl"
                    if path.exists():
                        yield source, path
        elif source == "vscode-workspace":
            for entry in entries(root, issues):
                if entry.is_dir(follow_symlinks=False):
                    for chat in entries(Path(entry.path) / "chatSessions", issues):
                        path = Path(chat.path)
                        if chat.is_file(follow_symlinks=False) and path.suffix in (".json", ".jsonl"):
                            yield source, path
        else:
            for entry in entries(root, issues):
                path = Path(entry.path)
                if entry.is_file(follow_symlinks=False) and path.suffix in (".json", ".jsonl"):
                    yield source, path


def replay_journal(lines):
    document = None
    for line in lines:
        if not line.strip():
            continue
        operation = json.loads(line)
        kind = operation["kind"]
        if kind == 0:
            document = operation["v"]
            continue
        if document is None:
            raise ValueError("journal is missing its initial snapshot")
        keys = operation["k"]
        if not keys:
            raise ValueError("unsupported root journal operation")
        parent = document
        for key in keys[:-1]:
            parent = parent[key]
        key = keys[-1]
        if kind == 1:
            parent[key] = operation["v"]
        elif kind == 2:
            values = parent.get(key) if isinstance(parent, dict) else parent[key]
            if values is None:
                values = []
                parent[key] = values
            if not isinstance(values, list):
                raise ValueError("journal array operation targets a non-array")
            if "i" in operation:
                index = operation["i"]
                if isinstance(index, bool) or not isinstance(index, int) or index < 0 or index > len(values):
                    raise ValueError("invalid journal array index")
                del values[index:]
            additions = operation.get("v", [])
            if not isinstance(additions, list):
                raise ValueError("invalid journal array additions")
            values.extend(additions)
        elif kind == 3:
            if isinstance(parent, dict):
                parent.pop(key, None)
            else:
                parent[key] = None
        else:
            raise ValueError(f"unsupported journal operation {kind}")
    if not isinstance(document, dict):
        raise ValueError("journal has no valid snapshot")
    return document


def load_session(source, path):
    with path.open(encoding="utf-8") as file:
        if source == "cli":
            messages = []
            for line in file:
                if not line.strip():
                    continue
                event = json.loads(line)
                if not isinstance(event, dict) or not isinstance(event.get("data", {}), dict):
                    raise ValueError("unsupported CLI event format")
                if event.get("type") in ("user.message", "assistant.message"):
                    messages.append({
                        "role": event["type"].split(".", 1)[0],
                        "timestamp": event.get("timestamp"),
                        "content": event.get("data", {}).get("content"),
                        "parent_agent_task_id": event.get("data", {}).get("parentAgentTaskId"),
                    })
            return path.parent.name, messages
        document = replay_journal(file) if path.suffix == ".jsonl" else json.load(file)
    if not isinstance(document, dict) or not isinstance(document.get("requests"), list):
        raise ValueError("unsupported VS Code session format")
    messages = []
    for request in document["requests"]:
        if not isinstance(request, dict):
            raise ValueError("unsupported VS Code request")
        message = request.get("message")
        if isinstance(message, dict):
            message = message.get("text")
        messages.append({"role": "user", "timestamp": request.get("timestamp"),
                         "content": message})
        if "response" in request:
            messages.append({"role": "assistant", "timestamp": request.get("responseTimestamp"),
                             "content": request["response"]})
    return str(document.get("sessionId") or path.stem), messages


def inventory(source_roots, start, end):
    selected, issues = [], []
    seen = set()
    skipped_old = 0
    for source, path in candidates(source_roots, issues):
        try:
            if path.stat().st_mtime < start.timestamp():
                skipped_old += 1
                continue
            readable_path(source_roots, source, str(path))
            session_id, messages = load_session(source, path)
            times = []
            missing = False
            for message in messages:
                try:
                    times.append(timestamp(message["timestamp"]))
                except (ValueError, TypeError, OverflowError, OSError):
                    missing = True
            if missing:
                issues.append({"path": str(path), "issue": "message timestamp unavailable"})
            if any(message["content"] is None for message in messages):
                issues.append({"path": str(path), "issue": "message content unavailable"})
            if not any(start <= time < end for time in times):
                continue
            if session_id in seen:
                issues.append({"path": str(path), "issue": "duplicate session ID; compare copies"})
            seen.add(session_id)
            selected.append({"source": source, "path": str(path), "session_id": session_id,
                             "messages": len(messages)})
        except (OSError, ValueError, TypeError, KeyError, IndexError) as error:
            issues.append({"path": str(path), "issue": f"{type(error).__name__}: {error}"})
    return {"sessions": selected, "issues": issues, "skipped_older_files": skipped_old,
            "sources": [{"source": source, "path": str(path), "exists": path.exists()}
                        for source, path in source_roots]}


def readable_path(source_roots, source, requested):
    path = Path(requested).resolve(strict=True)
    if not any(kind == source and path.is_relative_to(root.resolve())
               for kind, root in source_roots):
        raise ValueError("session path is outside the configured local history roots")
    if source == "cli" and path.name != "events.jsonl":
        raise ValueError("not a CLI session log")
    if source != "cli" and (path.suffix not in (".json", ".jsonl") or
                            (source == "vscode-workspace" and path.parent.name != "chatSessions")):
        raise ValueError("not a VS Code session file")
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    scan = commands.add_parser("list", help="list sessions with activity in the interval")
    scan.add_argument("--start", required=True, help="inclusive ISO timestamp with timezone")
    scan.add_argument("--end", required=True, help="exclusive ISO timestamp with timezone")
    show = commands.add_parser("read", help="read a session returned by list")
    show.add_argument("--source", required=True,
                      choices=("cli", "vscode-workspace", "vscode-empty", "vscode-transferred"))
    show.add_argument("--path", required=True)
    args = parser.parse_args()
    try:
        source_roots = roots()
        if args.command == "list":
            start, end = timestamp(args.start), timestamp(args.end)
            if end <= start:
                raise ValueError("end must be later than start")
            result = inventory(source_roots, start, end)
        else:
            path = readable_path(source_roots, args.source, args.path)
            session_id, messages = load_session(args.source, path)
            result = {"session_id": session_id, "messages": messages}
        json.dump(result, sys.stdout, ensure_ascii=False)
        print()
    except (OSError, ValueError, TypeError, KeyError, IndexError) as error:
        print(f"history: {type(error).__name__}: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
