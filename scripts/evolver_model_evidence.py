"""Record one model-generated Evolver candidate on the disposable small subject."""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import platform
import shutil
import subprocess
import sys
import time
from pathlib import Path

import httpx
import yaml

from orbit.evolver.launch.config import load_run_spec
from orbit.evolver.launch.contract import LaunchContext
from orbit.evolver.launch.registry import load_bench
from orbit.evolver.orchestrator.state.journal import RoundJournal


def compare_scores(root: Path, node_id: str) -> dict:
    splits = {}
    for split, baseline, candidate in (
        ("train", "vanilla", node_id + "_confirm"),
        ("held_out", "C0_sealed_test", node_id + "_sealed_test"),
    ):
        arms = []
        for folder in (baseline, candidate):
            groups: dict[str, list[dict]] = {}
            for path in (root / "run/runs" / folder).glob("*_k*.json"):
                record = json.loads(path.read_text())
                if record["infra_error"] is not None:
                    raise ValueError("comparison contains an infrastructure failure")
                groups.setdefault(record["task_id"], []).append(record)
            if not groups or any(len(items) != 2 or {r["k"] for r in items} != {0, 1} for items in groups.values()):
                raise ValueError("comparison requires two complete attempts per task")
            arms.append({task: all(r["success"] for r in records) for task, records in groups.items()})
        left, right = arms
        if left.keys() != right.keys():
            raise ValueError("comparison task sets differ")
        splits[split] = {
            "tasks": len(left),
            "base_passed": sum(left.values()),
            "candidate_passed": sum(right.values()),
            "fixed": [t for t in left if not left[t] and right[t]],
            "regressed": [t for t in left if left[t] and not right[t]],
            "per_task": {t: {"base": left[t], "candidate": right[t]} for t in sorted(left)},
        }
    return {"candidate": node_id, "splits": splits}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--config", type=Path, default=Path.home() / ".orbit" / "config.json")
    parser.add_argument("--execute-model-call", action="store_true", required=True)
    args = parser.parse_args()
    repo = Path(__file__).resolve().parents[1]
    git_path = shutil.which("git")
    if git_path is None:
        raise RuntimeError("git is required")

    def git(root: Path, *arguments: str) -> str:
        return subprocess.check_output([git_path, *arguments], cwd=root, text=True).strip()

    if git(repo, "status", "--porcelain"):
        raise RuntimeError("commit the evidence runner before execution")
    root = args.output.resolve()
    root.mkdir(parents=True, exist_ok=False)

    def save(name: str, value) -> None:
        (root / name).write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str), encoding="utf-8")

    subject = root / "subject"
    subprocess.run(
        [sys.executable, str(repo / "scripts/setup_small_real_subject.py"), "--subject", str(subject)], check=True
    )
    config = json.loads(args.config.read_text(encoding="utf-8"))
    provider = config["providers"]["deepseek"]
    model = config["agents"]["defaults"]["model"].removeprefix("deepseek/")
    base_url = provider.get("apiBase") or "https://api.deepseek.com"
    key = provider.get("apiKey")
    if not key:
        raise RuntimeError("configured DeepSeek credential missing")
    run_config = root / "run.yaml"
    run_config.write_text(
        yaml.safe_dump(
            {
                "bench": "appworld",
                "repo_root": str(subject),
                "base_sha": git(subject, "rev-parse", "HEAD"),
                "work_dir": str(root / "run"),
                "funnel": {
                    "k_screen": 1,
                    "k_confirm": 2,
                    "budget": {"max_why_per_round": 1, "candidates_per_why": 1, "recombinations_per_round": 0},
                    "termination": {"max_rounds": 1, "patience": 1},
                },
                "bench_config": {"timeout": 120},
            }
        ),
        encoding="utf-8",
    )
    template = repo / "benchmarks/evolver/subject_template"
    manifest = {
        "orbit_commit": git(repo, "rev-parse", "HEAD"),
        "uv_lock_sha256": hashlib.sha256((repo / "uv.lock").read_bytes()).hexdigest(),
        "python": platform.python_version(),
        "worktree_clean": True,
        "subject_base": git(subject, "rev-parse", "HEAD"),
        "requested_model": model,
        "max_calls": 1,
        "max_output_tokens": 4096,
        "fixture_scope": "public small subject; API model receives source and train failures only",
        "inputs_sha256": {
            str(p.relative_to(template)): hashlib.sha256(p.read_bytes()).hexdigest() for p in template.rglob("*.py")
        },
    }
    save("manifest.json", manifest)
    calls = 0

    def call(messages: list) -> str:
        nonlocal calls
        if calls >= 1:
            raise RuntimeError("single model-call budget exhausted")
        calls += 1
        payload = {"model": model, "messages": messages, "temperature": 0, "max_tokens": 4096}
        save("model-request.json", payload)
        began = time.monotonic()
        try:
            with httpx.Client(timeout=120) as client:
                response = client.post(
                    base_url.rstrip("/") + "/chat/completions", json=payload, headers={"Authorization": "Bearer " + key}
                )
                response.raise_for_status()
                data = response.json()
            save("model-response.json", data)
            save(
                "call-receipt.json",
                {
                    "elapsed_seconds": time.monotonic() - began,
                    "calls": calls,
                    "requested_model": model,
                    "reported_model": data.get("model"),
                    "usage": data.get("usage"),
                },
            )
            return data["choices"][0]["message"]["content"]
        except Exception as error:
            save(
                "call-failure.json",
                {"error_type": type(error).__name__, "calls": calls, "elapsed_seconds": time.monotonic() - began},
            )
            raise

    spec = load_run_spec(run_config)
    build = load_bench("appworld", repo_root=subject)
    bundle = build(LaunchContext(spec=spec, models={"design": call, "driver": None, "verdict": None}))
    journal = RoundJournal(bundle.journal_path)
    try:
        if bundle.precheck:
            bundle.precheck()
        bundle.run_cold_start()
        orch = bundle.build_orchestrator()
        result = orch.run("C0", journal, root_node=bundle.root_node)
        save("rounds.json", journal.load())
        save("sealed.json", bundle.unseal(journal.load(), orch) if bundle.unseal else {})
        outcomes = [outcome for round_result in result.rounds for outcome in round_result.outcomes]
        save("outcomes.json", [dataclasses.asdict(outcome) for outcome in outcomes])
        if result.rounds and result.rounds[-1].promoted:
            save("comparison.json", compare_scores(root, journal.load()[-1]["next_parent_id"]))
        for outcome in outcomes:
            node_path = root / "run" / "nodes" / (outcome.node_id + ".json")
            node = json.loads(node_path.read_text())
            sha = node.get("git_commit_sha")
            if sha:
                (root / (outcome.node_id + ".diff")).write_text(
                    git(subject, "diff", spec.base_sha, sha), encoding="utf-8"
                )
        print(json.dumps({"model_calls": calls, "rounds": journal.load(), "evidence": str(root)}, default=str))
    except Exception as error:
        save("run-failure.json", {"error_type": type(error).__name__, "model_calls": calls})
        raise


if __name__ == "__main__":
    main()
