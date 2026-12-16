"""Submit a repair to orbitd, inspect it, then attach a host-run comparison."""

import argparse
import difflib
import hashlib
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def request(port, path, body=None):
    token = os.environ["ORBITD_TOKEN"]
    url = f"http://127.0.0.1:{port}/turns{path}"
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    req = urllib.request.Request(url, None if body is None else json.dumps(body).encode(), headers)
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect)
    try:
        with client.open(req, timeout=10) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        raise SystemExit(f"orbitd HTTP {exc.code}: {exc.read(160).decode()}") from None


def test(work, check):
    # Only run the operator-selected script, never a command from a model reply.
    env = {k: os.environ[k] for k in ("SystemRoot", "TEMP", "TMP", "PATH") if k in os.environ}
    run = subprocess.run(
        [sys.executable, "-I", "-B", "-X", "utf8", str(check)],
        cwd=work,
        env=env,
        capture_output=True,
        timeout=60,
    )
    output = (run.stdout + run.stderr).decode("utf8", "replace").replace("\r\n", "\n").strip()
    return run.returncode, output[-4000:] or f"exit {run.returncode}"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["submit", "diff", "review"])
    parser.add_argument("record", type=Path, help="New or existing run directory outside the workspace")
    parser.add_argument("--port", type=int, default=9062)
    parser.add_argument("--workspace")
    parser.add_argument("--work", type=Path)
    parser.add_argument("--target")
    parser.add_argument("--check", type=Path)
    parser.add_argument("--prompt", type=Path)
    args = parser.parse_args()
    folder = args.record.resolve()
    meta = folder / "run.json"
    if args.action == "submit" and not meta.exists():
        if not all((args.work, args.workspace, args.target, args.check, args.prompt)):
            parser.error("new submission requires --work --workspace --target --check --prompt")
        work = args.work.resolve(strict=True)
        check = args.check.resolve(strict=True)
        target = (work / args.target).resolve(strict=True)
        name = target.relative_to(work).as_posix()
        if folder.is_relative_to(work) or check.is_relative_to(work):
            parser.error("check script and run directory must be outside workspace")
        prompt = args.prompt.read_text(encoding="utf-8-sig").strip()
        code, before = test(work, check)
        print(before, flush=True)
        if code != 1:
            parser.error("expected a reproducible baseline failure with exit code 1")
        folder.mkdir(parents=True, exist_ok=False)
        (folder / "original").write_bytes(target.read_bytes())
        record = dict(
            work=str(work),
            check=str(check),
            check_hash=digest(check),
            target=name,
            before=before,
            workspace=args.workspace,
            prompt=prompt,
            key=os.urandom(16).hex(),
        )
        meta.write_text(json.dumps(record), encoding="utf8")
    record = json.loads(meta.read_text(encoding="utf8"))
    if args.action == "submit":
        payload = dict(
            workspace=record["workspace"],
            request_key=record["key"],
            conversation_id=record["key"],
            text=record["prompt"],
        )
        if record.get("id"):
            previous = request(args.port, "/" + record["id"])
            if previous["conversation_id"] != record["key"]:
                raise SystemExit("Wrong daemon or run directory")
        turn = request(args.port, "", payload)
        if turn["turn_id"] != record.get("id", turn["turn_id"]):
            raise SystemExit("Turn ID changed. Check daemon state directory.")
        record["id"] = turn["turn_id"]
        pending = folder / "pending.json"
        pending.write_text(json.dumps(record), encoding="utf8")
        pending.replace(meta)
        print(turn["status"], f"http://127.0.0.1:{args.port}/console/#{turn['turn_id']}")
        return

    endpoint = "/" + record["id"]
    turn = request(args.port, endpoint)
    if turn["status"] != "completed" or turn["conversation_id"] != record["key"]:
        raise SystemExit("Review blocked: " + turn["status"])
    work = Path(record["work"])
    name = record["target"]
    target = work / name
    if target.resolve() != target:
        raise SystemExit("Target path changed")
    original = (folder / "original").read_text(encoding="utf8")
    candidate = target.read_bytes()
    lines = difflib.unified_diff(
        original.splitlines(True),
        candidate.decode("utf8").replace("\r\n", "\n").splitlines(True),
        "a/" + name,
        "b/" + name,
    )
    patch = "".join(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n" for line in lines)
    print(patch or "No changes")
    if args.action == "diff":
        (folder / "inspected").write_bytes(candidate)
        return
    check = Path(record["check"])
    inspected = folder / "inspected"
    if not inspected.exists() or candidate != inspected.read_bytes() or digest(check) != record["check_hash"]:
        raise SystemExit("Candidate or check changed after inspection")
    code, after = test(work, check)
    if target.read_bytes() != candidate:
        raise SystemExit("Target changed during verification")
    print(after)
    review = dict(
        target=name,
        patch=patch,
        before=record["before"],
        after=after,
        exit=code,
        digest=hashlib.sha256(candidate).hexdigest(),
    )
    request(args.port, endpoint + "/review", review)
    raise SystemExit(code)


if __name__ == "__main__":
    main()
