"""Open one Jira ticket per new failure through a Jira Automation webhook.

Automation answers without an issue key, so failures that were sent are recorded
in JIRA_TICKETS. If a run dies between the request and that record, the failure is
sent again; the rule in docs/jira-automation.md looks up the failure_id label and
drops the repeat.
"""

import json
import os
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import requests

from .constants import JOINTS, OVERHEAT
from .warehouse import query

PENDING = """
SELECT failure_id, run_id, robot_id, joint, mode, failed_at, start_s, peak, threshold,
       detector, confidence
FROM V_FAILURES
WHERE ticket_sent_at IS NULL AND split = 'evaluation'
ORDER BY failed_at
"""
UNITS = {"motor_overheat": "C", "encoder_dropout": "mrad", "controller_instability": "A"}


def payload(row) -> dict:
    mode, joint = row.mode.replace("_", " "), JOINTS[int(row.joint)]
    unit = UNITS[row.mode]
    return {
        "failure_id": row.failure_id,
        "summary": f"[{row.robot_id}] {mode} on {joint}",
        "priority": "High" if row.mode == OVERHEAT else "Medium",
        "labels": ["fleetscope", row.mode, row.failure_id],
        "description": (
            f"Run {row.run_id}, joint {int(row.joint)} ({joint}), at {row.failed_at} UTC "
            f"(t = {row.start_s:.2f} s).\n"
            f"Peak {row.peak:.1f} {unit}, rule threshold {row.threshold:.1f} {unit}. "
            f"Detector: {row.detector}, confidence {row.confidence:.2f}.\n"
            f"Plot: fleetscope plot {row.run_id} --joint {int(row.joint)} --at {row.start_s:.2f}"
        ),
    }


def send_new(connection, url: str, token: str | None = None) -> int:
    headers = {"X-Automation-Webhook-Token": token} if token else {}
    pending = query(connection, PENDING)
    for row in pending.itertuples():
        response = requests.post(url, json=payload(row), headers=headers, timeout=15)
        response.raise_for_status()
        connection.cursor().execute(
            "INSERT INTO JIRA_TICKETS (failure_id, sent_at) SELECT %s, SYSDATE()",
            (row.failure_id,),
        )
    return len(pending)


@contextmanager
def mock_jira(outbox: Path):
    """Local stand-in for the automation rule: one JSON line per ticket it opens."""
    outbox.parent.mkdir(parents=True, exist_ok=True)
    seen = set()
    if outbox.exists():
        seen = {json.loads(line)["failure_id"] for line in outbox.read_text().splitlines()}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            issue = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if issue["failure_id"] not in seen:
                seen.add(issue["failure_id"])
                with outbox.open("a") as f:
                    f.write(json.dumps({"key": f"FLEET-{len(seen)}", **issue}) + "\n")
            self.send_response(200)
            self.end_headers()

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/"
    finally:
        server.shutdown()
        server.server_close()


def open_tickets(connection, root: str) -> int:
    """Use JIRA_WEBHOOK_URL if it is set, else the local stand-in."""
    if url := os.environ.get("JIRA_WEBHOOK_URL"):
        sent = send_new(connection, url, os.environ.get("JIRA_WEBHOOK_TOKEN"))
    else:
        with mock_jira(Path(root) / "jira_outbox.jsonl") as url:
            sent = send_new(connection, url)
    return sent
