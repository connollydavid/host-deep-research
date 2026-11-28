#!/usr/bin/env python3
"""host-deep-research: one task in; a report, a source ledger and a receipt out.

This runner is embedded in the Rust shim. It executes the pinned OpenCode
binary in an isolated scratch tree, reads the real reply and fetch records from
the v2.4.2 database, maps the arm's native output through its adapter, and
validates the run contract. It never scores the report; the selection and
confirmation harness do that.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import contract  # noqa: E402
import schema  # noqa: E402
from adapters import hffmnnj, null as null_adapter  # noqa: E402

PINS = json.loads((HERE / "pins.json").read_text())
ARM_LINES = {
    "hffmnnj": (
        "Use the installed hffmnnj deep-research plugin and its library: run its workflow over the question. "
        "Write your output in the current working directory. "
        "Do not ask clarifying questions; proceed with stated assumptions."
    ),
}
ARM_ADAPTERS = {"null": null_adapter, "hffmnnj": hffmnnj}


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n")


def task_question(task: dict, scratch: Path) -> str:
    if task["kind"] == "house":
        return task["question"]
    dataset = scratch / "simpleqa.csv"
    if not dataset.is_file():
        dataset.parent.mkdir(parents=True, exist_ok=True)
        urllib.request.urlretrieve(schema.DATASET_URL, dataset)
    if sha256_file(dataset) != schema.DATASET_SHA256:
        raise SystemExit("the SimpleQA dataset does not match the frozen digest")
    rows = list(csv.DictReader(dataset.open(newline="", encoding="utf-8")))
    return rows[task["source"]["row"]]["problem"]


def prompt_for(arm: str, task: dict, scratch: Path) -> str:
    question = task_question(task, scratch)
    if arm == "null":
        frozen = (HERE / "prompts" / "null.md").read_text()
        return f"{frozen}\n\nQuestion: {question}\n"
    return f"{ARM_LINES[arm]}\n\nQuestion: {question}\n"


def arm_config(arm: str) -> dict:
    model = PINS["model"]
    config = {
        "$schema": "https://opencode.ai/config.json",
        "model": f"{model['provider']}/{model['route']}",
        "provider": {
            model["provider"]: {
                "npm": "@ai-sdk/openai-compatible",
                "name": model["provider"],
                "options": {
                    "baseURL": f"https://{model['provider']}/v1",
                    "apiKey": f"{{env:{model['bearer_env']}}}",
                },
                "models": {
                    model["route"]: {
                        "name": f"{model['route']} (strata)",
                        "limit": {
                            "context": model["max_input_tokens"],
                            "input": model["max_input_tokens"],
                            "output": model["max_output_tokens"],
                        },
                    }
                },
            }
        },
        "lsp": False,
        "plugins": [],
        "websearch": {"provider": PINS["search"]["provider"]},
    }
    if arm == "hffmnnj":
        config["plugins"] = [
            {
                "package": f"file://{HERE / 'arms' / 'hffmnnj'}",
                "options": {"embedding": {"mode": "off"}},
            }
        ]
    return config


def state_text(state: dict) -> str:
    content = state.get("content")
    if isinstance(content, list):
        text = "\n".join(
            part.get("text", "")
            for part in content
            if isinstance(part, dict) and isinstance(part.get("text"), str)
        )
        if text.strip():
            return text
    output = state.get("output")
    return output if isinstance(output, str) else ""


def fetch_aliases(url: str) -> list[str]:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if not (host == "wikipedia.org" or host.endswith(".wikipedia.org")):
        return []
    marker = "/api/rest_v1/page/summary/"
    if marker in parsed.path:
        title = parsed.path.split(marker, 1)[1]
        return [f"https://{host}/wiki/{title}"] if title else []
    from urllib.parse import parse_qs

    query = parse_qs(parsed.query)
    if parsed.path.endswith("/w/api.php"):
        titles = query.get("titles") or []
        if titles and titles[0].strip():
            return [f"https://{host}/wiki/{titles[0].strip().replace(' ', '_')}"]
    if parsed.path.endswith("/w/index.php"):
        titles = query.get("title") or []
        if titles and titles[0].strip():
            return [f"https://{host}/wiki/{titles[0].strip().replace(' ', '_')}"]
    return []


def read_replies(root: Path) -> list[dict]:
    db = root / "data" / "opencode" / "opencode.db"
    if not db.is_file():
        return []
    connection = None
    try:
        connection = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        rows = connection.execute(
            "SELECT json_extract(data, '$.model.providerID'), "
            "json_extract(data, '$.model.id') FROM session_message WHERE type = 'assistant'"
        ).fetchall()
    except sqlite3.Error:
        return []
    finally:
        if connection is not None:
            connection.close()
    return [
        {"provider": provider, "model": model}
        for provider, model in rows
        if isinstance(provider, str) and isinstance(model, str)
    ]


def read_fetches(root: Path) -> list[tuple[str, str]]:
    db = root / "data" / "opencode" / "opencode.db"
    if not db.is_file():
        return []
    connection = None
    try:
        connection = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        rows = connection.execute(
            "SELECT data FROM session_part WHERE data LIKE '%\"name\":\"webfetch\"%'"
        ).fetchall()
    except sqlite3.Error:
        return []
    finally:
        if connection is not None:
            connection.close()
    fetches: list[tuple[str, str]] = []
    for (raw,) in rows:
        try:
            part = json.loads(raw)
        except json.JSONDecodeError:
            continue
        state = part.get("state") or {}
        if state.get("status") != "completed":
            continue
        url = (state.get("input") or {}).get("url")
        output = state_text(state)
        if isinstance(url, str) and output.strip():
            fetches.append((url, output))
    return fetches


def read_websearch(root: Path) -> list[dict]:
    db = root / "data" / "opencode" / "opencode.db"
    if not db.is_file():
        return []
    connection = None
    try:
        connection = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        rows = connection.execute(
            "SELECT data FROM session_part WHERE data LIKE '%\"name\":\"websearch\"%'"
        ).fetchall()
    except sqlite3.Error:
        return []
    finally:
        if connection is not None:
            connection.close()
    calls: list[dict] = []
    for (raw,) in rows:
        try:
            part = json.loads(raw)
        except json.JSONDecodeError:
            continue
        state = part.get("state") or {}
        metadata = state.get("metadata") or {}
        provider = metadata.get("provider") or (metadata.get("metadata") or {}).get("provider")
        calls.append({"provider": provider, "query": (state.get("input") or {}).get("query")})
    return calls


def parse_events(path: Path) -> dict:
    text: list[str] = []
    prompt_tokens = 0
    completion_tokens = 0
    tool_calls = 0
    if not path.exists():
        return {"text": "", "prompt_tokens": 0, "completion_tokens": 0, "tool_calls": 0}
    for line in path.read_text(errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if event.get("type") == "text":
            text.append((event.get("part") or {}).get("text", ""))
        elif event.get("type") == "step_finish":
            tokens = (event.get("part") or {}).get("tokens") or {}
            prompt_tokens += int(tokens.get("input", 0) or 0)
            completion_tokens += int(tokens.get("output", 0) or 0)
        elif event.get("type") == "tool_use":
            tool_calls += 1
    return {
        "text": "\n".join(part for part in text if part).strip(),
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "tool_calls": tool_calls,
    }


def prepare_native(arm: str, work: Path, root: Path, draw: Path, parsed: dict) -> Path:
    native = draw / "native"
    native.mkdir(parents=True, exist_ok=True)
    if arm == "null":
        for name in ("report.md", "sources.json"):
            if (work / name).is_file():
                shutil.copyfile(work / name, native / name)
        return native
    candidates = [
        root / "data" / "opencode-deep-research" / "library" / "notes",
        root / "home" / ".local" / "share" / "opencode-deep-research" / "library" / "notes",
    ]
    library = next((path for path in candidates if path.is_dir()), None)
    if library is not None:
        shutil.copytree(library, native / "notes", dirs_exist_ok=True)
    if not (native / "report.md").exists():
        candidates = [path for path in work.rglob("*.md") if native not in path.parents]
        if candidates:
            report = min(candidates, key=lambda path: (len(path.parts), -path.stat().st_mtime))
            shutil.copyfile(report, native / "report.md")
        elif parsed["text"]:
            (native / "report.md").write_text(parsed["text"] + "\n")
    return native


def merge_fetch_log(draw: Path, fetches: list[tuple[str, str]]) -> None:
    entries: list[dict] = []
    seen: set[str] = set()
    log = draw / "fetch-log.jsonl"
    if log.is_file():
        for line in log.read_text().splitlines():
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            url = entry.get("url")
            snapshot = entry.get("snapshot")
            if not isinstance(url, str) or not isinstance(snapshot, str):
                continue
            source = draw / snapshot
            if not source.is_file():
                continue
            key = contract.canonical_url(url)
            if key in seen:
                continue
            target = draw / "snapshots" / f"agent-{len(entries)}-{Path(snapshot).name}"
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            entries.append({"url": url, "status": entry.get("status", 200), "snapshot": str(target.relative_to(draw))})
            seen.add(key)
    for index, (url, output) in enumerate(fetches, 1):
        key = contract.canonical_url(url)
        if key in seen:
            continue
        target = draw / "snapshots" / f"main-{index}.txt"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(output)
        entries.append({"url": url, "status": 200, "snapshot": str(target.relative_to(draw))})
        seen.add(key)
    with log.open("w") as handle:
        for entry in entries:
            handle.write(json.dumps(entry) + "\n")


def run(args: argparse.Namespace) -> int:
    task = json.loads(Path(args.task).read_text())
    schema.validate_task(task)
    draw = Path(args.out)
    draw.mkdir(parents=True, exist_ok=True)
    scratch = Path(args.scratch) if args.scratch else Path(tempfile.mkdtemp(prefix="host-deep-research-"))
    root = scratch / f"{args.arm}-{task['key'].split('/', 1)[-1]}"
    if root.exists():
        shutil.rmtree(root)
    for part in ("home", "config/opencode", "data", "cache", "state", "work"):
        (root / part).mkdir(parents=True, exist_ok=True)
    write_json(root / "config" / "opencode" / "opencode.json", arm_config(args.arm))
    work = root / "work"
    prompt = prompt_for(args.arm, task, root)
    (draw / "prompt.txt").write_text(prompt)
    write_json(root / "task.json", task)
    write_json(work / "task.json", task)
    env = {
        "HOME": str(root / "home"),
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "XDG_CONFIG_HOME": str(root / "config"),
        "XDG_DATA_HOME": str(root / "data"),
        "XDG_CACHE_HOME": str(root / "cache"),
        "XDG_STATE_HOME": str(root / "state"),
        "OPENCODE_DISABLE_AUTOUPDATE": "1",
        "OPENCODE_DISABLE_MODELS_FETCH": "1",
        "OPENCODE_ENABLE_EXA": "1",
        "ROPE_BEARER": os.environ.get("ROPE_BEARER", ""),
    }
    started = time.time()
    events_path = root / "events.jsonl"
    stderr_path = root / "stderr.log"
    timed_out = False
    with events_path.open("wb") as stdout, stderr_path.open("wb") as stderr:
        try:
            completed = subprocess.run(
                [args.opencode, "run", "--format", "json", "--auto", prompt],
                cwd=work,
                env=env,
                stdout=stdout,
                stderr=stderr,
                timeout=PINS["caps"]["wall_seconds"],
            )
            exit_code = completed.returncode
        except subprocess.TimeoutExpired:
            exit_code = 124
            timed_out = True
    wall = time.time() - started
    parsed = parse_events(events_path)
    fetches: list[tuple[str, str]] = []
    for url, output in read_fetches(root):
        fetches.append((url, output))
        fetches.extend((alias, output) for alias in fetch_aliases(url))
    websearch = read_websearch(root)
    providers = sorted({call["provider"] for call in websearch if isinstance(call.get("provider"), str) and call["provider"]})
    measured = providers[0] if len(providers) == 1 else (",".join(providers) if providers else "none")
    native_search = sorted(
        {
            (urlparse(url).hostname or "").lower()
            for url, _ in fetches
            if any((urlparse(url).hostname or "").endswith(host) for host in PINS["search"]["engine_hosts"])
        }
    )
    replies = read_replies(root)
    (draw / "replies.jsonl").write_text("".join(json.dumps(reply) + "\n" for reply in replies))
    used = {
        "prompt_tokens": parsed["prompt_tokens"],
        "completion_tokens": parsed["completion_tokens"],
        "tool_calls": parsed["tool_calls"],
        "wall_seconds": round(wall, 1),
    }
    over = [key for key, cap in PINS["caps"].items() if used.get(key, 0) > cap]
    native = prepare_native(args.arm, work, root, draw, parsed)
    merge_fetch_log(draw, fetches)
    write_json(draw / "task.json", task)
    pins_digest = sha256_file(HERE / "pins.json")
    meta = {
        "harness": {
            "tag": PINS["harness"]["tag"],
            "binary_sha256": PINS["harness"]["binary_sha256"],
        },
        "model": {
            "provider": PINS["model"]["provider"],
            "route": PINS["model"]["route"],
            "deployment_id": PINS["model"]["deployment_id"],
            "backend": PINS["model"]["backend"],
            "max_input_tokens": PINS["model"]["max_input_tokens"],
            "max_output_tokens": PINS["model"]["max_output_tokens"],
        },
        "search_provider": measured,
        "native_search": native_search,
        "arm_options": {"embedding": "off"} if args.arm == "hffmnnj" else {},
        "status": "live",
        "caps": PINS["caps"],
        "fetches": sorted({url for url, _ in fetches}),
        "digests": {
            "task": schema.task_digest(task),
            "harness_pin": pins_digest,
            "model_pin": pins_digest,
            "arm_config": sha256_file(root / "config" / "opencode" / "opencode.json"),
            "prompt": sha256_text(prompt),
            "replies": sha256_file(draw / "replies.jsonl"),
        },
    }
    adapter_result = "void"
    adapter_reason = ""
    try:
        adapter_result = ARM_ADAPTERS[args.arm].convert(native, task, draw, meta)
    except contract.ContractError as error:
        adapter_reason = str(error)
    result = {"status": "void", "reason": ""}
    contract_ok = False
    if timed_out or over:
        result = {
            "status": "void",
            "reason": "budget exhausted: "
            + ", ".join(f"{key} {used[key]} > {PINS['caps'][key]}" for key in over)
            + (", wall timeout" if timed_out else ""),
        }
    elif adapter_result == "valid":
        try:
            detail = contract.validate_output(draw, args.arm, task["key"], meta)
            contract_ok = True
            result = {"status": "valid", **detail}
        except contract.ContractError as error:
            result = {"status": "void", "reason": str(error)}
    elif adapter_result == "excluded":
        try:
            exclusion = contract.validate_exclusion(draw, args.arm, task["key"])
            result = {"status": "excluded", "reason": exclusion["reason"]}
        except contract.ContractError as error:
            result = {"status": "void", "reason": str(error)}
    else:
        result = {"status": "void", "reason": adapter_reason or "the adapter produced no contract output"}
    valid = contract_ok and result.get("status") == "valid"
    summary = {
        "product": PINS["product"],
        "task": task["key"],
        "arm": args.arm,
        "valid": valid,
        "status": result.get("status"),
        "reason": result.get("reason", ""),
        "exit_code": exit_code,
        "timed_out": timed_out,
        "wall_seconds": round(wall, 1),
        "used": used,
        "search_provider": measured,
        "native_search": native_search,
        "replies": len(replies),
        "contract_ok": contract_ok,
        "detail": result,
        "recorded": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    write_json(draw / "result.json", summary)
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    if not args.keep:
        shutil.rmtree(root, ignore_errors=True)
    return 0 if valid else 1


def self_test() -> int:
    temp = Path(tempfile.mkdtemp(prefix="host-deep-research-selftest-"))
    try:
        task = {
            "key": "self-test/paris",
            "kind": "house",
            "question": "What is the capital of France?",
            "must_cover": [{"entity": "Paris", "aliases": ["paris"]}],
        }
        task["digest"] = schema.task_digest(task)
        draw = temp / "draw"
        draw.mkdir(parents=True)
        url = "https://en.wikipedia.org/w/index.php?title=Paris&oldid=1387772859"
        quote = "Paris is the capital and largest city of France"
        (draw / "report.md").write_text(f"Paris is the capital of France. {url}\n")
        write_json(draw / "sources.json", {"sources": [{"url": url, "quote": quote, "locator": "lead"}]})
        (draw / "fetch-log.jsonl").write_text(
            json.dumps({"url": "https://en.wikipedia.org/wiki/Paris", "status": 200, "snapshot": "snapshots/page.txt"}) + "\n"
        )
        (draw / "snapshots").mkdir()
        (draw / "snapshots" / "page.txt").write_text(quote + "\n")
        meta = {
            "harness": {"tag": PINS["harness"]["tag"], "binary_sha256": PINS["harness"]["binary_sha256"]},
            "model": PINS["model"],
            "search_provider": PINS["search"]["provider"],
            "native_search": [],
            "arm_options": {},
            "status": "live",
            "caps": PINS["caps"],
            "digests": {
                "task": schema.task_digest(task),
                "harness_pin": sha256_text("harness"),
                "model_pin": sha256_text("model"),
                "arm_config": sha256_text("config"),
                "prompt": sha256_text("prompt"),
                "replies": sha256_text("replies"),
            },
        }
        write_json(draw / "receipt.json", {
            "task": task["key"], "arm": "null", "status": "live",
            "harness": meta["harness"], "model": meta["model"],
            "search_provider": meta["search_provider"],
            "native_search": [], "arm_options": {},
            "budget": {"caps": PINS["caps"], "used": {"prompt_tokens": 0, "completion_tokens": 0, "tool_calls": 0, "wall_seconds": 0}},
            "config_digests": meta["digests"],
        })
        (draw / "replies.jsonl").write_text(
            json.dumps({"provider": PINS["model"]["provider"], "model": PINS["model"]["route"]}) + "\n"
        )
        contract.validate_output(draw, "null", task["key"], meta)
        if contract.canonical_url(url) != "https://en.wikipedia.org/wiki/Paris":
            raise SystemExit("canonical_url did not map the permalink")
        print("self-test: contract, receipt, reply ledger and canonical URL pass")
        return 0
    finally:
        shutil.rmtree(temp, ignore_errors=True)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--task")
    parser.add_argument("--out")
    parser.add_argument("--opencode")
    parser.add_argument("--arm", default=PINS["default_arm"], choices=sorted(ARM_ADAPTERS))
    parser.add_argument("--scratch")
    parser.add_argument("--keep", action="store_true")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args(argv)
    if args.self_test:
        return self_test()
    if not args.task or not args.out or not args.opencode:
        parser.error("--task, --out and --opencode are required")
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
