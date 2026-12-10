"""Export R0 request accounting on a clean commit and rebuild it without execution."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import platform
import shutil
import subprocess
from collections import Counter
from dataclasses import asdict
from pathlib import Path

from .models import RequestFate
from .r0 import run_r0_scheduler_track


def rebuild(rows: list[dict]) -> dict:
    ids = {row["message_id"]: row for row in rows}
    if len(ids) != len(rows):
        raise ValueError("duplicate request IDs")
    known_fates = {fate.value for fate in RequestFate}
    for row in rows:
        if row["fate"] not in known_fates or not row["handle_resolved"]:
            raise ValueError(f"missing fate or unresolved Handle: {row['message_id']}")
        fate = row["fate"]
        expected = 0 if fate in {"cancelled_before_start", "merged_into_running_turn"} else 1
        if row["invocations"] != expected:
            raise ValueError(f"invocation/fate mismatch: {row['message_id']}")
        if fate == "merged_into_running_turn":
            parent = ids.get(row["merged_into"])
            if (
                parent is None
                or parent is row
                or parent["conversation"] != row["conversation"]
                or parent["invocations"] != 1
            ):
                raise ValueError(f"invalid merge target: {row['message_id']}")
        elif row["merged_into"] is not None:
            raise ValueError("unexpected merge target")
    return {
        "accepted_requests": len(rows),
        "conversation_count": len({row["conversation"] for row in rows}),
        "fate_counts": dict(sorted(Counter(row["fate"] for row in rows).items())),
        "runner_invocations": sum(row["invocations"] for row in rows),
        "lost_requests": 0,
        "unresolved_handles": 0,
        "unexpected_duplicate_executions": 0,
    }


def verify(root: Path) -> dict:
    manifest = json.loads((root / "manifest.json").read_text())
    raw = (root / "requests.jsonl").read_bytes()
    if hashlib.sha256(raw).hexdigest() != manifest["requests_sha256"]:
        raise ValueError("request record digest mismatch")
    summary = rebuild([json.loads(line) for line in raw.splitlines()])
    expected = json.loads((root / "summary.json").read_text())
    if summary != expected:
        raise ValueError("summary does not match request records")
    metrics = manifest["runtime_metrics"]
    for key, value in summary.items():
        if metrics[key] != value:
            raise ValueError(f"runtime aggregate mismatch: {key}")
    if not manifest["runtime_passed"] or not manifest["worktree_clean"]:
        raise ValueError("runtime gate or clean-checkout gate failed")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("run", "verify"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    root = args.output.resolve()
    if args.mode == "run":
        repo = Path(__file__).resolve().parents[4]
        git_path = shutil.which("git")
        if git_path is None:
            raise RuntimeError("git is required")

        def git(*arguments: str) -> str:
            return subprocess.check_output([git_path, *arguments], cwd=repo, text=True).strip()

        if git("status", "--porcelain"):
            raise RuntimeError("commit source changes before collecting evidence")
        commit = git("rev-parse", "HEAD")
        lock_hash = hashlib.sha256((repo / "uv.lock").read_bytes()).hexdigest()
        rows: list[dict] = []
        result = asyncio.run(run_r0_scheduler_track(request_records=rows))
        if git("status", "--porcelain") or git("rev-parse", "HEAD") != commit:
            raise RuntimeError("source changed during execution")
        if hashlib.sha256((repo / "uv.lock").read_bytes()).hexdigest() != lock_hash:
            raise RuntimeError("dependency lock changed during execution")
        summary = rebuild(rows)
        root.mkdir(parents=True, exist_ok=False)
        raw = "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows).encode()
        (root / "requests.jsonl").write_bytes(raw)
        (root / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
        manifest = {
            "commit": commit,
            "uv_lock_sha256": lock_hash,
            "worktree_clean": True,
            "python": platform.python_version(),
            "platform": platform.platform(),
            "scope": "deterministic in-process scheduler request accounting",
            "command": "python -m benchmarks.orbitbench.packs.runtime.scheduler_evidence run --output " + str(root),
            "requests_sha256": hashlib.sha256(raw).hexdigest(),
            "runtime_metrics": asdict(result),
            "runtime_passed": result.passed,
        }
        (root / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(json.dumps(verify(root), indent=2))


if __name__ == "__main__":
    main()
