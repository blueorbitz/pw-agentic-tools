import contextlib
import datetime as dt
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock


SPEC = importlib.util.spec_from_file_location("history", Path(__file__).with_name("history.py"))
history = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(history)
UTC = dt.timezone.utc
START = dt.datetime(2026, 12, 14, tzinfo=UTC)
END = dt.datetime(2026, 12, 21, tzinfo=UTC)


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.cli = root / "cli"
        self.code = root / "workspaceStorage"
        self.empty = root / "emptyWindowChatSessions"
        self.roots = [("cli", self.cli), ("vscode-workspace", self.code),
                      ("vscode-empty", self.empty)]

    def write(self, path, value, *, modified=END):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value, encoding="utf-8")
        os.utime(path, (modified.timestamp(), modified.timestamp()))
        return path

    def cli_event(self, role, time, content):
        return {"type": f"{role}.message", "timestamp": time,
                "data": {"content": content}}

    def test_selects_activity_at_start_but_not_exclusive_end_and_reads_whole_session(self):
        events = [
            self.cli_event("user", "2026-12-13T23:59:59Z", "earlier"),
            self.cli_event("assistant", "2026-12-14T00:00:00Z", "inside"),
            self.cli_event("user", "2026-12-21T00:00:00Z", "later"),
        ]
        path = self.write(self.cli / "one/events.jsonl",
                          "\n".join(json.dumps(event) for event in events))
        end_only = self.cli_event("user", "2026-12-21T00:00:00Z", "outside")
        self.write(self.cli / "two/events.jsonl", json.dumps(end_only))
        result = history.inventory(self.roots, START, END)
        self.assertEqual([item["session_id"] for item in result["sessions"]], ["one"])
        self.assertNotIn("earlier", json.dumps(result))
        _, messages = history.load_session("cli", path)
        self.assertEqual([message["content"] for message in messages],
                         ["earlier", "inside", "later"])

    def test_replays_vscode_journal_set_append_truncate_and_delete(self):
        journal = [
            {"kind": 0, "v": {"sessionId": "chat", "requests": [], "remove": "x"}},
            {"kind": 2, "k": ["requests"], "v": [
                {"timestamp": 1797292800000, "message": {"text": "first"}},
                {"timestamp": 1797379200000, "message": {"text": "replaced"}},
            ]},
            {"kind": 2, "k": ["requests"], "i": 1, "v": [
                {"timestamp": 1797379200000, "message": {"text": "second"},
                 "responseTimestamp": 1797379200000, "response": [{"value": "answer"}]},
            ]},
            {"kind": 1, "k": ["requests", 0, "message", "text"], "v": "updated"},
            {"kind": 3, "k": ["remove"]},
        ]
        path = self.write(self.code / "workspace/chatSessions/chat.jsonl",
                          "\n".join(json.dumps(operation) for operation in journal))
        document = history.replay_journal(json.dumps(item) for item in journal)
        self.assertNotIn("remove", document)
        session_id, messages = history.load_session("vscode-workspace", path)
        self.assertEqual(session_id, "chat")
        self.assertEqual([message["content"] for message in messages],
                         ["updated", "second", [{"value": "answer"}]])
        self.assertEqual(len(history.inventory(self.roots, START, END)["sessions"]), 1)

    def test_reads_snapshot_and_flags_duplicate_copies(self):
        request = {"timestamp": int(START.timestamp() * 1000),
                   "message": {"text": "prompt"}}
        document = {"sessionId": "same", "requests": [request]}
        self.write(self.code / "workspace/chatSessions/same.json", json.dumps(document))
        self.write(self.empty / "same.json", json.dumps(document))
        result = history.inventory(self.roots, START, END)
        self.assertEqual(len(result["sessions"]), 2)
        self.assertTrue(any("duplicate" in issue["issue"] for issue in result["issues"]))

    def test_reports_malformed_and_untimed_sessions_and_skips_older_files(self):
        self.write(self.cli / "bad/events.jsonl", "{broken")
        self.write(self.cli / "untimed/events.jsonl",
                   json.dumps(self.cli_event("user", None, "unknown")))
        self.write(self.cli / "old/events.jsonl", "{not read",
                   modified=START - dt.timedelta(seconds=1))
        result = history.inventory(self.roots, START, END)
        self.assertEqual(result["skipped_older_files"], 1)
        self.assertEqual(len(result["issues"]), 2)
        self.assertTrue(any("timestamp unavailable" in item["issue"] for item in result["issues"]))
        self.assertTrue(any("JSONDecodeError" in item["issue"] for item in result["issues"]))

    def test_rejects_bad_journals(self):
        for entries in (
            [{"kind": 1, "k": ["a"], "v": 1}],
            [{"kind": 0, "v": {}}, {"kind": 9, "k": ["a"]}],
            [{"kind": 0, "v": {"a": []}}, {"kind": 2, "k": ["a"], "i": 3}],
            [{"kind": 0, "v": {"a": []}}, {"kind": 2, "k": ["a"], "v": "invalid"}],
        ):
            with self.subTest(entries=entries), self.assertRaises(ValueError):
                history.replay_journal(json.dumps(entry) for entry in entries)

    def test_disallows_paths_outside_local_roots(self):
        path = self.write(Path(self.temp.name) / "outside/events.jsonl", "")
        with self.assertRaises(ValueError):
            history.readable_path(self.roots, "cli", str(path))

    def test_cli_reports_invalid_range_and_supports_offset_timestamps(self):
        self.assertEqual(history.timestamp("2026-12-14T08:00:00+08:00"), START)
        stderr = io.StringIO()
        with mock.patch.object(history, "roots", return_value=self.roots), \
             mock.patch("sys.argv", ["history.py", "list", "--start", END.isoformat(),
                                    "--end", START.isoformat()]), \
             contextlib.redirect_stderr(stderr):
            self.assertEqual(history.main(), 1)
        self.assertIn("end must be later", stderr.getvalue())

    def test_command_round_trip_preserves_agent_message_origin(self):
        event = self.cli_event("user", START.isoformat(), "agent request")
        event["data"]["parentAgentTaskId"] = "task"
        path = self.write(self.cli / "session/events.jsonl", json.dumps(event))
        with mock.patch.object(history, "roots", return_value=self.roots):
            output = io.StringIO()
            with mock.patch("sys.argv", ["history.py", "list", "--start", START.isoformat(),
                                         "--end", END.isoformat()]), contextlib.redirect_stdout(output):
                self.assertEqual(history.main(), 0)
            session = json.loads(output.getvalue())["sessions"][0]
            self.assertNotIn("agent request", output.getvalue())
            output = io.StringIO()
            with mock.patch("sys.argv", ["history.py", "read", "--source", session["source"],
                                         "--path", session["path"]]), contextlib.redirect_stdout(output):
                self.assertEqual(history.main(), 0)
        self.assertEqual(session["path"], str(path))
        self.assertEqual(json.loads(output.getvalue())["messages"][0]["parent_agent_task_id"], "task")

    def test_inventory_does_not_cap_large_batches(self):
        for index in range(125):
            event = self.cli_event("user", START.isoformat(), str(index))
            self.write(self.cli / str(index) / "events.jsonl", json.dumps(event))
        result = history.inventory(self.roots, START, END)
        self.assertEqual(len(result["sessions"]), 125)
        self.assertEqual(result["issues"], [])

    def test_errors_enumerating_storage_are_reported(self):
        with mock.patch.object(history.os, "scandir", side_effect=PermissionError("denied")):
            result = history.inventory(self.roots, START, END)
        self.assertEqual(len(result["issues"]), len(self.roots))
        self.assertTrue(all("PermissionError" in issue["issue"] for issue in result["issues"]))


if __name__ == "__main__":
    unittest.main()
