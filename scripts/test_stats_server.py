#!/usr/bin/env python3
"""Tests for stats_server.py. Run: python3 scripts/test_stats_server.py"""

import json
import os
import tempfile
import time
import unittest
from datetime import datetime, time as clock, timedelta, timezone
from pathlib import Path

from stats_server import get_today_stats


def utc_stamp(local_time, days=0):
    """Timestamp as Claude Code logs it (UTC) for a local time today (+ days)."""
    local = datetime.combine(datetime.now().date() + timedelta(days=days), local_time)
    return local.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def assistant(message_id, tokens, ts, block="text"):
    return {"type": "assistant", "sessionId": "s1", "timestamp": ts,
            "message": {"id": message_id, "usage": {"output_tokens": tokens}, "content": [{"type": block}]}}


def user(content, ts, **extra):
    return {"type": "user", "sessionId": "s1", "timestamp": ts, "message": {"content": content}, **extra}


class StatsTest(unittest.TestCase):
    def stats(self, *entries):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "project"
            project.mkdir()
            (project / "session.jsonl").write_text("".join(json.dumps(e) + "\n" for e in entries))
            return get_today_stats(Path(tmp))

    def test_response_split_over_lines_counts_once(self):
        ts = utc_stamp(clock(12))
        stats = self.stats(
            assistant("m1", 100, ts), assistant("m1", 100, ts, "tool_use"), assistant("m1", 100, ts, "tool_use"),
            assistant("m2", 50, ts),
        )
        self.assertEqual(stats["outputTokens"], 150)
        self.assertEqual(stats["assistantMessages"], 2)
        self.assertEqual(stats["toolCalls"], 2)

    def test_only_typed_messages_count_as_user(self):
        ts = utc_stamp(clock(12))
        stats = self.stats(
            user("hello", ts),
            user([{"type": "text", "text": "with a picture"}, {"type": "image"}], ts),
            user([{"type": "tool_result", "content": "ok"}], ts),
            user("injected", ts, isMeta=True),
        )
        self.assertEqual(stats["userMessages"], 2)
        self.assertEqual(stats["sessions"], 1)

    def test_today_is_the_local_day(self):
        original = os.environ.get("TZ")
        try:
            for zone in ("Asia/Taipei", "America/Los_Angeles", "UTC"):
                with self.subTest(zone=zone):
                    os.environ["TZ"] = zone
                    time.tzset()
                    stats = self.stats(
                        assistant("yesterday", 1, utc_stamp(clock(23, 30), days=-1)),
                        assistant("early", 10, utc_stamp(clock(0, 30))),
                        assistant("late", 100, utc_stamp(clock(23, 30))),
                        assistant("tomorrow", 1000, utc_stamp(clock(0, 30), days=1)),
                    )
                    self.assertEqual(stats["outputTokens"], 110)
        finally:
            if original is None:
                os.environ.pop("TZ", None)
            else:
                os.environ["TZ"] = original
            time.tzset()

    def test_no_claude_data(self):
        self.assertEqual(get_today_stats(Path("/nonexistent"))["outputTokens"], 0)


if __name__ == "__main__":
    unittest.main()
