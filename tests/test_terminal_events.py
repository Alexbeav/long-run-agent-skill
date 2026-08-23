import json
import pathlib
import subprocess
import sys
import tempfile
import time
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[1]
HARNESS = ROOT / "scripts" / "mission_harness.py"
TERMINAL = ROOT / "scripts" / "mission_terminal_events.py"
WATCHER = ROOT / "scripts" / "watch_live_file.py"


def run(script: pathlib.Path, root: pathlib.Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(script), "--root", str(root), *args]
        if script == HARNESS
        else [sys.executable, str(script), str(root), *args],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=True,
    )


class TerminalEventTests(unittest.TestCase):
    def test_artifact_close_forward_ack_exactly_once(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            run(HARNESS, root, "init")
            started = json.loads(run(HARNESS, root, "run", "start", "--goal", "terminal smoke").stdout)
            artifact = root / "proof.txt"
            artifact.write_text("completed\n", encoding="utf-8")
            run(
                HARNESS,
                root,
                "run",
                "close",
                "--outcome",
                "done",
                "--command",
                "create proof",
                "--test",
                "proof is non-empty",
                "--artifact",
                "proof.txt",
            )
            emit_args = [
                "--root",
                str(root),
                "emit",
                "--run-id",
                started["run_id"],
                "--kind",
                "completed",
                "--summary",
                "done",
                "--artifact",
                "proof.txt",
            ]
            first = json.loads(subprocess.run([sys.executable, str(TERMINAL), *emit_args], text=True, capture_output=True, check=True).stdout)
            second = json.loads(subprocess.run([sys.executable, str(TERMINAL), *emit_args], text=True, capture_output=True, check=True).stdout)
            self.assertTrue(first["created"])
            self.assertFalse(second["created"])
            event_id = first["event"]["event_id"]
            forwarded = json.loads(subprocess.run([sys.executable, str(TERMINAL), "--root", str(root), "forward", "--event-id", event_id], text=True, capture_output=True, check=True).stdout)
            self.assertEqual(forwarded["event"]["delivery_attempts"], 1)
            subprocess.run([sys.executable, str(TERMINAL), "--root", str(root), "ack", "--event-id", event_id, "--by", "parent"], check=True, capture_output=True, text=True)
            retried = json.loads(subprocess.run([sys.executable, str(TERMINAL), "--root", str(root), "forward", "--event-id", event_id], text=True, capture_output=True, check=True).stdout)
            self.assertTrue(retried["already_acknowledged"])
            self.assertEqual(retried["event"]["delivery_attempts"], 1)
            pending = json.loads(subprocess.run([sys.executable, str(TERMINAL), "--root", str(root), "pending"], text=True, capture_output=True, check=True).stdout)
            self.assertEqual(pending["pending_count"], 0)

    def test_watcher_exits_when_run_becomes_dormant(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            live = pathlib.Path(tmp) / "live.md"
            live.write_text("# Live Control\n\n## Agent Status\n- Status: running\n", encoding="utf-8")
            process = subprocess.Popen(
                [sys.executable, str(WATCHER), str(live), "--quiet-initial", "--interval", "0.1", "--exit-on-status", "dormant"],
                cwd=ROOT,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            try:
                time.sleep(0.2)
                live.write_text("# Live Control\n\n## Agent Status\n- Status: dormant\n", encoding="utf-8")
                process.communicate(timeout=5)
                self.assertEqual(process.returncode, 0)
            finally:
                if process.poll() is None:
                    process.kill()
