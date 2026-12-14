import asyncio
import hashlib
import json
from dataclasses import replace

import pytest

from orbit.agent.spine_runner import AgentTurnRunner
from orbit.agent.verification import load_verifier, verify
from orbit.spine import ChatType, Origin, Source, TurnRequest
from orbit.spine.verification import ArtifactCheck, DeliveryReport
from tests.test_agent_loop_max_iter_synthesis import _make_agent, _ToolThenSynthProvider


def request():
    return TurnRequest(
        origin=Origin.USER,
        source=Source(channel="worker", chat_id="job", sender_id="local", chat_type=ChatType.DM),
        text="repair",
    )


@pytest.mark.parametrize(
    "execution, verdict, decision",
    [
        ("completed", "passed", "accepted"),
        ("completed", "failed", "review_artifact"),
        ("interrupted", "passed", "review_execution"),
        ("interrupted", "failed", "review_artifact"),
        ("completed", "error", "review_verifier"),
        ("completed", "unchecked", "unchecked"),
        ("skipped", "passed", "review_execution"),
        ("unknown", "passed", "review_execution"),
    ],
)
def test_decision(execution, verdict, decision):
    assert DeliveryReport(execution, ArtifactCheck(verdict)).decision == decision


async def test_exhausted_agent_preserves_execution_when_verification_passes(tmp_path):
    provider = _ToolThenSynthProvider()
    agent = _make_agent(tmp_path, provider)
    calls = []

    async def check(req):
        calls.append(req)
        return ArtifactCheck("passed", "tests_passed")

    async def emit(event):
        pass

    req = request()
    try:
        outcome = await AgentTurnRunner(agent, stream=False, verifier=check).run(req, emit, lambda: [])
        assert outcome.delivery.execution == "interrupted"
        assert outcome.delivery.artifact.verdict == "passed"
        assert outcome.delivery.decision == "review_execution"
        assert calls == [req]
        assert provider.tool_iterations == 2 and provider.synth_calls == 1
    finally:
        await agent.close()


async def test_contract_scope_and_file_evidence(tmp_path):
    w = tmp_path / "work"
    w.mkdir()
    assert load_verifier(tmp_path, w) is None
    rule = dict(
        path="out.txt", sha256=hashlib.sha256(b"ok").hexdigest(), prompt_sha256=hashlib.sha256(b"repair").hexdigest()
    )
    config = tmp_path / "delivery.json"
    config.write_text(json.dumps({"job": rule}))
    verifier = load_verifier(tmp_path, w)
    req = request()
    assert (await verifier(req)).reason == "missing_file"
    (w / "out.txt").write_bytes(b"wrong")
    assert (await verifier(req)).reason == "digest_mismatch"
    (w / "out.txt").write_bytes(b"ok")
    assert (await verifier(req)).verdict == "passed"
    assert (await verifier(replace(req, text="other"))).verdict == "unchecked"
    assert (await verifier(replace(req, source=replace(req.source, chat_id="other")))).verdict == "unchecked"
    config.write_text(json.dumps({"job": dict(rule, path="../delivery.json")}))
    assert (await load_verifier(tmp_path, w)(req)).reason == "invalid_path"
    config.write_text(json.dumps({"job": dict(rule, sha256="bad")}))
    with pytest.raises(ValueError):
        load_verifier(tmp_path, w)


async def test_verifier_errors_timeout_and_cancellation():
    async def broken(req):
        raise RuntimeError("private details")

    async def stuck(req):
        await asyncio.Future()

    assert await verify(broken, request()) == ArtifactCheck("error", "verifier_error")
    assert await verify(stuck, request(), timeout=0.01) == ArtifactCheck("error", "timeout")
    task = asyncio.create_task(verify(stuck, request()))
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
