#!/usr/bin/env python3
"""stats_server.py — Serve real-time Claude Code stats to the Vibe Bike ESP32.

Scans ~/.claude/projects/ session JSONL files for today's usage data and serves
live stats over HTTP. The ESP32 polls this endpoint every 30s to show Claude Code
activity on the dashboard.

Usage:
    python3 scripts/stats_server.py              # Defaults to port 8888
    python3 scripts/stats_server.py --port 9999  # Custom port

The ESP32 fetches:  GET http://<your-mac-ip>:8888/stats
Response:
    {
      "date": "2026-02-27",
      "userMessages": 42,
      "assistantMessages": 100,
      "sessions": 5,
      "toolCalls": 38,
      "outputTokens": 12345
    }
"""

import argparse
import json
import socket
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

CLAUDE_DIR = Path.home() / ".claude"
PROJECTS_DIR = CLAUDE_DIR / "projects"


def local_day(timestamp):
    """Local calendar date of a JSONL timestamp (these are UTC, e.g. "...T01:02:03.456Z")."""
    try:
        return datetime.fromisoformat(timestamp.replace("Z", "+00:00")).astimezone().date()
    except (AttributeError, ValueError):
        return None


def is_typed_message(entry):
    """True for a prompt the user sent. Tool results are also logged as type "user"."""
    if entry.get("isMeta"):
        return False
    content = entry.get("message", {}).get("content", [])
    if isinstance(content, list):
        return not any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content)
    return True


def get_today_stats(projects_dir=PROJECTS_DIR):
    """Scan all session JSONL files for today's usage data (real-time)."""
    today = date.today()
    midnight = datetime.combine(today, datetime.min.time()).timestamp()

    user_messages = 0
    tool_calls = 0
    session_ids = set()
    # A response is logged once per content block, each line repeating the usage
    # of the whole response, so keep one token count per message id.
    output_by_message = {}

    for jsonl_file in projects_dir.glob("*/*.jsonl"):
        try:
            # Skip files not modified today (optimization)
            if jsonl_file.stat().st_mtime < midnight:
                continue

            with open(jsonl_file, encoding="utf-8") as f:
                for line_number, line in enumerate(f):
                    try:
                        entry = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(entry, dict):
                        continue

                    entry_type = entry.get("type", "")
                    if entry_type not in ("assistant", "user"):
                        continue
                    if local_day(entry.get("timestamp")) != today:
                        continue

                    if entry_type == "assistant":
                        msg = entry.get("message", {})
                        message_id = msg.get("id") or (str(jsonl_file), line_number)
                        out_tok = msg.get("usage", {}).get("output_tokens", 0)
                        output_by_message[message_id] = max(out_tok, output_by_message.get(message_id, 0))

                        # Count tool use in assistant messages
                        content = msg.get("content", [])
                        if isinstance(content, list):
                            for block in content:
                                if isinstance(block, dict) and block.get("type") == "tool_use":
                                    tool_calls += 1
                    elif is_typed_message(entry):
                        user_messages += 1

                    session_id = entry.get("sessionId", "")
                    if session_id:
                        session_ids.add(session_id)

        except Exception:
            # Skip files we can't read
            continue

    return {
        "date": today.isoformat(),
        "userMessages": user_messages,
        "assistantMessages": len(output_by_message),
        "sessions": len(session_ids),
        "toolCalls": tool_calls,
        "outputTokens": sum(output_by_message.values()),
    }


class StatsHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/stats" or self.path == "/":
            stats = get_today_stats()
            body = json.dumps(stats).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, format, *args):
        print(f"[{self.log_date_time_string()}] {args[0]}")


def get_local_ip():
    """Get the machine's local network IP address."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def main():
    parser = argparse.ArgumentParser(description="Serve Claude Code stats to ESP32")
    parser.add_argument("--port", type=int, default=8888, help="Port to listen on (default: 8888)")
    args = parser.parse_args()

    local_ip = get_local_ip()
    server = HTTPServer(("0.0.0.0", args.port), StatsHandler)

    print(f"Claude Code Stats Server (real-time)")
    print(f"  Scanning: {PROJECTS_DIR}/*/**.jsonl")
    print(f"  Serving:  http://{local_ip}:{args.port}/stats")
    print(f"")
    print(f"  Set in config.h:")
    print(f'    #define STATS_SERVER_IP   "{local_ip}"')
    print(f"    #define STATS_SERVER_PORT  {args.port}")
    print(f"")
    print(f"Press Ctrl+C to stop.")

    # Show current stats
    stats = get_today_stats()
    print(f"\nToday's stats ({stats['date']}):")
    print(f"  User msgs:     {stats['userMessages']}")
    print(f"  Asst msgs:     {stats['assistantMessages']}")
    print(f"  Sessions:      {stats['sessions']}")
    print(f"  Tool calls:    {stats['toolCalls']}")
    print(f"  Output tokens: {stats['outputTokens']}")
    print()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
        server.server_close()


if __name__ == "__main__":
    main()
