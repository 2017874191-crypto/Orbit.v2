"""Forward a turn and attach optional host verification before releasing its lane."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from orbit.agent.verification import Verifier, verify

if TYPE_CHECKING:
    from orbit.agent.loop import AgentLoop
    from orbit.spine.runner import Drain, Emit, TurnOutcome
    from orbit.spine.turn import TurnRequest


class AgentTurnRunner:
    def __init__(self, agent_loop: AgentLoop, *, stream: bool, verifier: Verifier | None = None) -> None:
        self._verifier = verifier
        self._loop = agent_loop
        self._stream = stream

    async def run(self, req: TurnRequest, emit: Emit, drain: Drain) -> TurnOutcome:
        outcome = await self._loop.run_turn(req, emit, drain, stream=self._stream)
        if self._verifier is None:
            return outcome
        check = await verify(self._verifier, req)
        return replace(outcome, delivery=replace(outcome.delivery, artifact=check))
