"""Focused file reads keep ordinary pagination and workspace restrictions intact."""

import pytest

from orbit.agent.tools.filesystem import ReadFileTool
from orbit.config.orbit import RuntimeConfig


@pytest.fixture
def sample(tmp_path):
    p = tmp_path / "sample.go"
    p.write_text("\n".join(f"line {i}" for i in range(1, 201)), encoding="utf-8")
    return ReadFileTool(tmp_path, tmp_path, focused=True)


async def test_legacy_schema_and_default(tmp_path, sample):
    t = ReadFileTool(tmp_path, tmp_path)
    assert not RuntimeConfig().focused_reads
    assert RuntimeConfig(focusedReads=True).focused_reads
    assert "anchor" not in t.parameters["properties"]
    assert "200| line 200" in await t.execute("sample.go")
    assert "anchor" in sample.parameters["properties"]
    assert "200| line 200" in await sample.execute("sample.go")
    assert "Use offset=81" in await sample.execute("sample.go", anchor="line 1")


async def test_anchor_is_literal_and_honors_pagination(sample):
    r = await sample.execute("sample.go", anchor="line 1", offset=20, limit=2)
    assert r.startswith("100| line 100\n101| line 101\n")
    assert "Use offset=102" in r
    assert "No matching line" in await sample.execute("sample.go", anchor="line .*")
    assert "No matching line" in await sample.execute("sample.go", anchor="LINE")
    assert "Error:" in await sample.execute("sample.go", anchor=" ")
    assert "beyond end" in await sample.execute("sample.go", offset=201, anchor="line")
    assert "200| line 200" in await sample.execute("sample.go", limit=201)


async def test_limits(sample, tmp_path):
    assert "outside allowed directory" in await sample.execute("../sample.go", anchor="line 1")
    (tmp_path / "big").write_text("x" * 130000 + "\nfinal")
    assert "offset=2" in await sample.execute("big")
    assert (await sample.execute("big", anchor="final")).startswith("2| final")


def test_read_policy_leaves_persistent_history_untouched():
    from orbit.agent.loop.main import _with_read_hint

    history = [{"role": "system", "content": "trusted"}, {"role": "user", "content": "request"}]
    first = _with_read_hint(history)
    assert first == _with_read_hint(history)
    assert "anchor" in first[0]["content"]
    assert history[0]["content"] == "trusted" and first[1] == history[1]
    assert _with_read_hint(history[1:]) == history[1:]
    assert _with_read_hint([]) == []
