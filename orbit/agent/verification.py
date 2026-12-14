"""Optional trusted checks for one local workspace. Never run commands from a prompt."""

import asyncio
import hashlib
import json
import re
from collections.abc import Awaitable, Callable
from pathlib import Path

from orbit.spine.turn import TurnRequest
from orbit.spine.verification import ArtifactCheck

Verifier = Callable[[TurnRequest], Awaitable[ArtifactCheck]]
MAX_BYTES = 16 * 1024 * 1024


async def verify(verifier: Verifier, req: TurnRequest, timeout: float = 10) -> ArtifactCheck:
    try:
        async with asyncio.timeout(timeout):
            check = await verifier(req)
            if not isinstance(check, ArtifactCheck):
                raise TypeError("invalid verifier result")
            return check
    except TimeoutError:
        return ArtifactCheck("error", "timeout")
    except Exception:
        # Never send internal paths, credentials or the exception text to event consumers.
        return ArtifactCheck("error", "verifier_error")


def _check_file(workspace: Path, relative: str, expected: str) -> ArtifactCheck:
    root = workspace.resolve(strict=True)
    path = (root / relative).resolve()
    if Path(relative).anchor or not path.is_relative_to(root):
        return ArtifactCheck("error", "invalid_path")
    if not path.is_file():
        return ArtifactCheck("failed", "missing_file")
    with path.open("rb") as stream:
        content = stream.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        return ArtifactCheck("error", "too_large")
    digest = hashlib.sha256(content).hexdigest()
    if digest != expected:
        return ArtifactCheck("failed", "digest_mismatch", digest)
    return ArtifactCheck("passed", "digest_match", digest)


def load_verifier(state: Path, workspace: Path) -> Verifier | None:
    """Read once on worker startup. A contract checks final bytes, not authorship."""
    path = state / "delivery.json"
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return None
    contracts = json.loads(raw)
    if not isinstance(contracts, dict):
        raise ValueError("expected a conversation map in delivery.json")
    for rule in contracts.values():
        if (
            not isinstance(rule, dict)
            or set(rule) != {"path", "sha256", "prompt_sha256"}
            or not isinstance(rule["path"], str)
            or not rule["path"]
            or not all(
                isinstance(rule[k], str) and re.fullmatch("[0-9a-f]{64}", rule[k]) for k in ("sha256", "prompt_sha256")
            )
        ):
            raise ValueError("invalid delivery contract")

    async def check(req: TurnRequest) -> ArtifactCheck:
        rule = contracts.get(req.source.chat_id)
        if rule is None:
            return ArtifactCheck()
        if hashlib.sha256(req.text.encode()).hexdigest() != rule["prompt_sha256"]:
            return ArtifactCheck("unchecked", "different_prompt")
        return await asyncio.to_thread(_check_file, workspace, rule["path"], rule["sha256"])

    return check
