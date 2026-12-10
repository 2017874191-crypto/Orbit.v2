"""Kill a Worker or manager after a file write but before its tool-complete frame."""

from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from verify_orbitd import daemon, model_fixture, python_executable, wait_for, write_fixture_config
from verify_orbitd_manager_crash import wait_for_worker_exit

# Loaded only by fixture subprocesses through a temporary PYTHONPATH. Production code is unchanged.
STARTUP_HOOK = """
import json
import os
import asyncio
from pathlib import Path
from orbit.spine.scheduler import Scheduler
from orbit.spine.events import ToolEvent

original_init = Scheduler.__init__

def gated_init(self, runner, pools, sink):
    async def gated_sink(event):
        if isinstance(event, ToolEvent) and event.phase == "complete" and event.name == "edit_file":
            gate = Path(os.environ["ORBIT_TEST_WRITE_GATE"])
            pending = gate.with_suffix(".pending")
            pending.write_text(json.dumps({"pid": os.getpid()}), encoding="utf-8")
            pending.replace(gate)
            # Suspend before the Worker observer serializes the completion frame.
            await asyncio.wait_for(asyncio.Event().wait(), timeout=120)
        await sink(event)
    original_init(self, runner, pools, gated_sink)

Scheduler.__init__ = gated_init
"""


def verify(binary: Path, python: Path, root: Path, port: int, target: str) -> dict:
    state, workspace, hook = root / "state", root / "alpha", root / "hook"
    for directory in (state, workspace, hook):
        directory.mkdir(parents=True)
    marker = workspace / "target.txt"
    marker.write_text("anchor\n", encoding="utf-8")
    gate = root / "frame-blocked.json"
    (hook / "sitecustomize.py").write_text(STARTUP_HOOK, encoding="utf-8")
    write_fixture_config(state / "config.json", port)
    env = {
        "PYTHONPATH": os.pathsep.join((str(hook), str(Path(__file__).resolve().parents[2]))),
        "ORBIT_TEST_WRITE_GATE": str(gate),
    }
    workspaces = {"alpha": workspace}
    with patch.dict(os.environ, env), daemon(binary, python, state, workspaces, 1) as client:
        old_pid = wait_for(client.workers)["alpha"]
        code, turn = client.submit("alpha", "unreported-write", "edit-unreported")
        assert code == 202, (code, turn)
        turn_id = turn["turn_id"]
        wait_for(gate.exists, timeout=90)
        blocked = json.loads(gate.read_text(encoding="utf-8"))
        assert blocked == {"pid": old_pid}, blocked
        assert marker.read_text(encoding="utf-8") == "written\nanchor\n"
        before = wait_for(lambda: (events := client.events(turn_id)) and len(events) == 4 and events)
        assert [e["kind"] for e in before] == ["accepted", "dispatching", "running", "tool"], before
        assert before[-1]["data"]["phase"] == "start", before
        if target == "worker":
            os.kill(old_pid, signal.SIGTERM if sys.platform == "win32" else signal.SIGKILL)
            client.status(turn_id, "unknown")
            new_pid = wait_for(lambda: (pids := client.workers()) and pids["alpha"] != old_pid and pids["alpha"])
            code, retry = client.submit("alpha", "unreported-write", "edit-unreported")
            assert code == 200 and retry["turn_id"] == turn_id and retry["status"] == "unknown", retry
            assert marker.read_text(encoding="utf-8") == "written\nanchor\n"
        else:
            new_pid = None
        client.crash()
    wait_for_worker_exit(old_pid)

    # Restart against the same database, without the injection hook.
    with daemon(binary, python, state, workspaces, 1) as client:
        restarted_pid = wait_for(client.workers)["alpha"]
        code, retry = client.submit("alpha", "unreported-write", "edit-unreported")
        assert code == 200 and retry["turn_id"] == turn_id and retry["status"] == "unknown", retry
        retry_http_status = code
        history = client.events(turn_id)
        assert history[:-1] == before and history[-1]["kind"] == "unknown", history
        reason = "worker_exited" if target == "worker" else "manager_restarted"
        assert history[-1]["data"]["reason"] == reason, history
        inspection = subprocess.check_output(
            [str(binary), "inspect", "--listen", f"127.0.0.1:{client.port}", turn_id],
            env={**os.environ, "ORBITD_TOKEN": client.token},
            text=True,
            timeout=12,
        )
        assert "Status: unknown" in inspection and "edit_file start" in inspection, inspection
        assert "edit_file complete" not in inspection, inspection
        assert client.events(turn_id) == history
        code, fresh = client.submit("alpha", "after-unreported-write", "plain")
        assert code == 202, fresh
        client.status(fresh["turn_id"], "completed", timeout=90)
        assert marker.read_text(encoding="utf-8") == "written\nanchor\n"
    return {
        "fault_target": target,
        "turn_id": turn_id,
        "old_worker_pid": old_pid,
        "replacement_worker_pid": new_pid,
        "restarted_worker_pid": restarted_pid,
        "events_before_fault": before,
        "events_after_restart": history,
        "retry_http_status": retry_http_status,
        "file_written_lines": 1,
        "inspection": inspection,
        "next_turn_status": "completed",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--orbitd", type=Path, required=True)
    parser.add_argument("--python", type=Path, default=Path(sys.executable))
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    results = []
    with model_fixture() as port, tempfile.TemporaryDirectory(prefix="orbitd-unreported-") as directory:
        for target in ("worker", "manager"):
            results.append(
                verify(
                    args.orbitd.resolve(strict=True),
                    python_executable(args.python),
                    Path(directory) / target,
                    port,
                    target,
                )
            )
    report = {"passed": True, "execution_mode": "local_model_fixture", "cases": results}
    if args.report:
        with args.report.open("x", encoding="utf-8") as output:
            json.dump(report, output, ensure_ascii=False, indent=2)
    print(json.dumps(report, ensure_ascii=True, indent=2))
    print("PASS: unreported file writes remain single after retry and restart for both fault targets.")


if __name__ == "__main__":
    main()
