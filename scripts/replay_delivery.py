"""Replay reviewed Orbit10 T05 artifacts through the runtime verifier, without model calls."""

import argparse
import asyncio
import hashlib
import json
import sys
from dataclasses import asdict
from pathlib import Path

from orbit.agent.verification import verify
from orbit.spine import ChatType, Origin, Source, TurnRequest
from orbit.spine.verification import ArtifactCheck, DeliveryReport


async def replay(root: Path, case: str) -> dict:
    folder = root / "live" / case
    record = json.loads((folder / "result.json").read_text("utf8"))
    if record["task"] != "T05":
        raise ValueError("expected T05")
    work = folder / "work"
    req = TurnRequest(
        origin=Origin.USER,
        source=Source(channel="worker", chat_id=case, sender_id="local", chat_type=ChatType.DM),
        text=(work / "TASK.md").read_text("utf8"),
    )

    async def run_check(_: TurnRequest) -> ArtifactCheck:
        target = work / "registry.py"
        before = hashlib.sha256(target.read_bytes()).hexdigest()
        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            "-X",
            "utf8",
            str(root / "check.py"),
            "T05",
            str(work),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        try:
            output, _ = await proc.communicate()
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
        if hashlib.sha256(target.read_bytes()).hexdigest() != before:
            return ArtifactCheck("error", "changed_during_verification")
        if proc.returncode == 0 and output.strip() == b"PASS T05":
            return ArtifactCheck("passed", "registry_tests", before)
        if proc.returncode and b"test_write_effect_is_serial" in output and b"AssertionError" in output:
            return ArtifactCheck("failed", "write_barrier", before)
        return ArtifactCheck("error", "unexpected_check_result", before)

    check = await verify(run_check, req, timeout=90)
    return asdict(DeliveryReport(record["status"], check))


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="Trusted Orbit10 folder. Executes reviewed Python code.")
    root = parser.parse_args().root.resolve()
    expected = {
        "r1/T05-orbit": "review_execution",
        "fault/T05-off": "review_artifact",
        "fault/T05-on": "accepted",
    }
    evidence = {case: await replay(root, case) for case in expected}
    print(json.dumps(evidence, indent=2))
    if any(evidence[k]["decision"] != v for k, v in expected.items()):
        raise SystemExit(1)


if __name__ == "__main__":
    asyncio.run(main())
