#!/usr/bin/env python3
"""
Parity harness: four fixed cases through the real API, recorded for comparison.

Runs in-process against a throwaway data folder: a fresh SQLite database and a copy
of a fixed vector store. Your own database and vector store are never opened.
Every model call is recorded (rendered request, response, model, usage, duration).

    cd backend
    python scripts/parity/run.py --vector-store ~/backups/deviation-engine/2026-12-03-indexed/vector_store
    python scripts/parity/run.py ... --mode rag --case grounded   # one slice

Output: backend/parity/<git-sha>/<mode>/<case>/ with calls/NN_<agent>.txt,
calls.json, api.json (API responses) and meta.json (provenance, context checks).
Compare two runs with scripts/parity/judge.py.

The cases submit jobs through the six timeline/skeleton endpoints and record the
result resources after the jobs finish.
"""

import argparse
import asyncio
from contextlib import asynccontextmanager
import hashlib
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

BACKEND = Path(__file__).resolve().parents[2]
REPO = BACKEND.parent
sys.path.insert(0, str(BACKEND))

DEFAULT_MODEL = "gemini-4-neon-xhigh"
DEFAULT_PROXY = "http://localhost:8317/v1"

# Fixed premises. Change them only with a new baseline.
CASES = {
    "grounded": {
        "deviation_date": "1914-06-28",
        "deviation_description": (
            "Archduke Franz Ferdinand's driver takes the correct turn in Sarajevo; "
            "Gavrilo Princip never gets his shot and the Archduke survives the visit."
        ),
        "simulation_years": 15,
        "scenario_type": "local_deviation",
        "narrative_mode": "advanced_omniscient",
    },
    "speculative": {
        "deviation_date": "1900-01-01",
        "deviation_description": (
            "At midnight on 1 January 1900 every electrical phenomenon on Earth stops working: "
            "batteries, dynamos, telegraph lines and lightning all fall silent, while chemistry "
            "and steam power are unaffected."
        ),
        "simulation_years": 15,
        "scenario_type": "reality_fracture",
        "narrative_mode": "none",
    },
    "skeleton_edited": {
        "deviation_date": "1347-10-01",
        "deviation_description": (
            "The Genoese galleys fleeing Caffa are turned away from Messina and sink in a storm; "
            "the Black Death does not reach Europe by sea in 1347."
        ),
        "simulation_years": 15,
        "scenario_type": "global_deviation",
        "narrative_mode": "basic",
        # Deterministic edits applied to the generated draft before approval.
        "edit_description": (
            "A second plague wave reaches Venice overland from the Black Sea in 1351, "
            "but quarantine stations contain it within the lagoon."
        ),
        "added_event": {
            "event_date": "1355-05-01",
            "location": "Florence",
            "description": "Florentine bankers fund a network of quarantine stations along the trade routes.",
        },
    },
    "extension": {
        "deviation_date": "1962-10-27",
        "deviation_description": (
            "Vasili Arkhipov is not aboard submarine B-59; its captain fires the nuclear torpedo "
            "at the USS Beale during the Cuban Missile Crisis."
        ),
        "simulation_years": 8,
        "scenario_type": "local_deviation",
        "narrative_mode": "none",
        "additional_years": 7,
        "additional_context": "Follow how the superpowers rebuild arms control after the exchange.",
    },
}

RAG_FALLBACK_MARKERS = ("Smart Search retrieval failed", "fell back to Full Context")
GENERATION_RESULTS = {
    "/api/generate-timeline": "timeline",
    "/api/extend-timeline": "timeline",
    "/api/generate-skeleton": "skeleton",
    "/api/generate-from-skeleton": "timeline",
    "/api/generate-extension-skeleton": "skeleton",
    "/api/extend-from-skeleton": "timeline",
}


# ---------------------------------------------------------------------------
# Recording
# ---------------------------------------------------------------------------


def _fmt_messages(messages) -> str:
    from pydantic_ai.messages import ModelRequest, ModelResponse

    out = []
    for msg in messages:
        if isinstance(msg, ModelRequest):
            if msg.instructions:
                out.append(f"### instructions\n{msg.instructions}")
            for part in msg.parts:
                content = getattr(part, "content", None)
                if not isinstance(content, str):
                    content = json.dumps(getattr(part, "args", None) or repr(content), default=str)
                out.append(f"### request.{part.part_kind}\n{content}")
        elif isinstance(msg, ModelResponse):
            out.append(_fmt_response(msg.parts, prefix="history."))
    return "\n\n".join(out)


def _fmt_response(parts, prefix="") -> str:
    out = []
    for part in parts:
        if part.part_kind == "tool-call":
            args = part.args if isinstance(part.args, str) else json.dumps(part.args, indent=2, ensure_ascii=False)
            out.append(f"### {prefix}response.tool-call {part.tool_name}\n{args}")
        else:
            out.append(f"### {prefix}response.{part.part_kind}\n{getattr(part, 'content', '')}")
    return "\n\n".join(out)


@contextmanager
def record_model_calls(calls: list, calls_dir: Path):
    from pydantic_ai.models.wrapper import WrapperModel
    from app.services import llm_service

    class Recording(WrapperModel):
        def __init__(self, wrapped, agent_type):
            super().__init__(wrapped)
            self.agent_type = agent_type

        async def request(self, messages, model_settings, model_request_parameters):
            n = len(calls) + 1
            entry = {"n": n, "agent": self.agent_type, "requested_model": self.wrapped.model_name,
                     "system": getattr(self.wrapped, "system", None)}
            started = time.monotonic()
            text = _fmt_messages(messages)
            try:
                resp = await super().request(messages, model_settings, model_request_parameters)
            except Exception as e:
                entry.update(seconds=round(time.monotonic() - started, 1), error=f"{type(e).__name__}: {e}")
                calls.append(entry)
                (calls_dir / f"{n:02d}_{self.agent_type}.txt").write_text(text + f"\n\n### error\n{entry['error']}\n")
                raise
            usage = resp.usage
            entry.update(
                seconds=round(time.monotonic() - started, 1),
                response_model=resp.model_name,
                input_tokens=getattr(usage, "input_tokens", None),
                output_tokens=getattr(usage, "output_tokens", None),
            )
            calls.append(entry)
            (calls_dir / f"{n:02d}_{self.agent_type}.txt").write_text(
                text + "\n\n" + _fmt_response(resp.parts) + "\n"
            )
            return resp

    original = llm_service.resolve_model

    async def recording_factory(db, agent_type=None):
        model = await original(db, agent_type)
        name = getattr(agent_type, "value", str(agent_type))
        return Recording(model, name)

    try:
        llm_service.resolve_model = recording_factory
        yield
    finally:
        llm_service.resolve_model = original


class _WarningSink(logging.Handler):
    def __init__(self):
        super().__init__(logging.WARNING)
        self.records = []

    def emit(self, record):
        self.records.append(f"{record.name}: {record.getMessage()}")


# ---------------------------------------------------------------------------
# One mode, in its own process (env and service singletons are per process)
# ---------------------------------------------------------------------------


async def run_mode(mode: str, case_names: list, out_root: Path, store: Path, model: str, proxy: str):
    work = Path(tempfile.mkdtemp(prefix=f"parity-{mode}-"))
    shutil.copytree(store, work / "vector_store")
    os.environ.update({
        "VECTOR_STORE_PATH": str(work / "vector_store"),
        "VECTOR_STORE_ENABLED": "true",
        "DEBUG_AGENT_PROMPTS": "false",
        "RAG_DEBUG_MODE": "false",
    })

    # Swap the database before the app imports it.
    from sqlalchemy import event
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
    import app.database as database

    engine = create_async_engine(f"sqlite+aiosqlite:///{work / 'parity.db'}")
    event.listen(engine.sync_engine, "connect", database.set_sqlite_pragma)
    Session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    database.engine, database.AsyncSessionLocal = engine, Session

    from httpx import ASGITransport, AsyncClient
    from app.logging_config import configure_logging
    from app.main import app
    from app.services.generation_jobs import stop_jobs

    sink = _WarningSink()

    @asynccontextmanager
    async def parity_lifespan(_app):
        # The harness uses a fixed index. Only initialize the scratch database.
        configure_logging()
        root_logger = logging.getLogger()
        try:
            await database.init_db()
            root_logger.addHandler(sink)
            yield
        finally:
            await stop_jobs()
            root_logger.removeHandler(sink)
            await engine.dispose()
            shutil.rmtree(work, ignore_errors=True)

    transport = ASGITransport(app=app)
    async with (
        parity_lifespan(app),
        AsyncClient(transport=transport, base_url="http://parity", timeout=None) as client,
    ):
        if mode == "rag":  # fail in seconds, not after an hour of silent full-context fallbacks
            from app.services.vector_store_service import get_vector_store_service
            try:
                get_vector_store_service()._embed_texts(["parity precheck"], task_type="RETRIEVAL_QUERY", max_retries=1)
            except Exception as e:
                print(f"[rag] ABORTED: embeddings unavailable ({type(e).__name__}: {str(e)[:200]})", flush=True)
                return
            # That call is the connection test: explicit Smart Search needs Google to count as connected.
            from datetime import datetime, timezone
            from app.db_models import ConnectionCheckDB
            async with Session() as db:
                db.add(ConnectionCheckDB(provider="google", ok=True, checked_at=datetime.now(timezone.utc)))
                await db.commit()

        r = await client.put("/api/connections/cliproxy", json={"base_url": proxy})
        if r.status_code >= 400:
            raise RuntimeError(f"cliproxy connection -> {r.status_code}: {r.text[:500]}")
        r = await client.post("/api/models/enabled/cliproxy", json={"model_id": model})
        if not r.is_success:
            raise RuntimeError(f"enable model -> {r.status_code}: {r.text[:500]}")
        r = await client.put("/api/llm-config", json={"provider": "cliproxy", "model_name": model})
        if r.status_code >= 400:
            raise RuntimeError(f"llm-config -> {r.status_code}: {r.text[:500]}")

        for name in case_names:
            case_dir = out_root / mode / name
            if case_dir.exists():
                shutil.rmtree(case_dir)
            (case_dir / "calls").mkdir(parents=True)
            calls: list = []
            sink.records.clear()
            api: dict = {}
            started = time.monotonic()
            error = None
            try:
                with record_model_calls(calls, case_dir / "calls"):
                    await FLOWS[name](client, CASES[name], mode, api)
            except Exception as e:  # recorded, the other cases still run
                error = f"{type(e).__name__}: {e}"
            fallbacks = [w for w in sink.records if any(m in w for m in RAG_FALLBACK_MARKERS)]
            meta = {
                "case": name, "mode": mode, "git_sha": _git("rev-parse", "--short", "HEAD"),
                "context_mode": mode, "premise": CASES[name],
                "model": model, "proxy": proxy, "seconds": round(time.monotonic() - started, 1),
                "error": error, "rag_fallbacks": fallbacks, "warnings": sink.records[:50],
                "valid": error is None and not (mode == "rag" and fallbacks),
            }
            (case_dir / "api.json").write_text(json.dumps(api, indent=2, ensure_ascii=False, default=str))
            (case_dir / "calls.json").write_text(json.dumps(calls, indent=2))
            (case_dir / "meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False))
            status = "ok" if meta["valid"] else f"INVALID ({error or 'rag fell back to full context'})"
            print(f"[{mode}/{name}] {status} in {meta['seconds']}s, {len(calls)} model calls", flush=True)


async def _post(client, path, body, api, key):
    resource = GENERATION_RESULTS.get(path)
    headers = {"Idempotency-Key": str(uuid4())} if resource else None
    r = await client.post(path, json=body, headers=headers)
    response_body = r.json() if r.content else None
    api[key] = {"status": r.status_code, "body": response_body}
    if r.status_code >= 400:
        raise RuntimeError(f"{path} -> {r.status_code}: {r.text[:500]}")
    if resource is None:
        return response_body
    if r.status_code != 202:
        raise RuntimeError(f"{path} -> expected a job, got HTTP {r.status_code}")

    job_id = response_body["job_id"]
    while True:
        r = await client.get(f"/api/jobs/{job_id}")
        r.raise_for_status()
        job = r.json()
        if job["status"] not in ("queued", "running"):
            break
        await asyncio.sleep(1)

    if job["status"] != "succeeded":
        api[key]["job"] = job
        raise RuntimeError(f"{path} -> job {job_id} {job['status']}: {job.get('error')}")
    result_id = job.get(f"{resource}_id")
    if not result_id:
        raise RuntimeError(f"{path} -> job {job_id} succeeded without a {resource} ID")

    r = await client.get(f"/api/{resource}/{result_id}")
    r.raise_for_status()
    result = r.json()
    api[key] = {"status": r.status_code, "body": result}
    return result


def _create_body(c, context_mode):
    keys = ("deviation_date", "deviation_description", "simulation_years", "scenario_type", "narrative_mode")
    return {**{k: c[k] for k in keys}, "context_mode": context_mode}


async def flow_direct(client, c, context_mode, api):
    await _post(client, "/api/generate-timeline", _create_body(c, context_mode), api, "generate_timeline")


async def flow_skeleton_edited(client, c, context_mode, api):
    sk = await _post(client, "/api/generate-skeleton", _create_body(c, context_mode), api, "generate_skeleton")
    events = sorted(sk["events"], key=lambda e: e["event_order"])
    edited = events[min(2, len(events) - 1)]
    update = {
        "events_update": [
            {**{k: edited[k] for k in ("id", "event_date", "location", "event_order")},
             "description": c["edit_description"]},
            {"id": None, **c["added_event"], "event_order": len(events)},
        ],
        "deleted_event_ids": [events[-1]["id"]],
    }
    r = await client.put(f"/api/skeleton/{sk['id']}/events", json=update)
    api["edit_skeleton"] = {"status": r.status_code, "request": update, "body": r.json()}
    r.raise_for_status()
    await _post(client, f"/api/skeleton/{sk['id']}/approve", None, api, "approve")
    await _post(client, "/api/generate-from-skeleton",
                {"skeleton_id": sk["id"], "narrative_mode": c["narrative_mode"], "context_mode": context_mode},
                api, "generate_from_skeleton")


async def flow_extension(client, c, context_mode, api):
    tl = await _post(client, "/api/generate-timeline", _create_body(c, context_mode), api, "generate_timeline")
    ext = {"timeline_id": tl["id"], "additional_years": c["additional_years"],
           "additional_context": c["additional_context"], "narrative_mode": c["narrative_mode"], "context_mode": context_mode}
    await _post(client, "/api/extend-timeline", ext, api, "extend_timeline")
    sk = await _post(client, "/api/generate-extension-skeleton", ext, api, "generate_extension_skeleton")
    await _post(client, f"/api/skeleton/{sk['id']}/approve", None, api, "approve")
    await _post(client, "/api/extend-from-skeleton",
                {"timeline_id": tl["id"], "skeleton_id": sk["id"], "narrative_mode": c["narrative_mode"],
                 "context_mode": context_mode},
                api, "extend_from_skeleton")


FLOWS = {"grounded": flow_direct, "speculative": flow_direct,
         "skeleton_edited": flow_skeleton_edited, "extension": flow_extension}


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def _git(*args) -> str:
    return subprocess.run(["git", *args], cwd=REPO, capture_output=True, text=True).stdout.strip()


def _store_fingerprint(store: Path) -> dict:
    import sqlite3
    con = sqlite3.connect(f"file:{store / 'chroma.sqlite3'}?mode=ro", uri=True)
    rows = con.execute(
        "select c.name, count(e.id) from collections c join segments s on s.collection = c.id "
        "left join embeddings e on e.segment_id = s.id group by c.name"
    ).fetchall()
    con.close()
    digest = hashlib.sha256((store / "chroma.sqlite3").read_bytes()).hexdigest()[:16]
    return {"path": str(store), "chroma_sqlite_sha256_16": digest, "counts": dict(rows)}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--vector-store", required=True, type=Path, help="fixed vector store to copy for each mode")
    ap.add_argument("--mode", choices=["full", "rag", "both"], default="both")
    ap.add_argument("--case", choices=sorted(CASES), action="append", help="repeatable; default: all")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--proxy", default=os.getenv("CLIPROXY_BASE_URL", DEFAULT_PROXY))
    ap.add_argument("--out", type=Path, help="default: backend/parity/<git-sha>; reuse it to add a mode later")
    ap.add_argument("--_child", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args()

    store = args.vector_store.expanduser().resolve()
    cases = args.case or list(CASES)
    sha = _git("rev-parse", "--short", "HEAD")
    out = (args.out or BACKEND / "parity" / sha).resolve()

    if args._child:
        asyncio.run(run_mode(args.mode, cases, out, store, args.model, args.proxy))
        return

    out.mkdir(parents=True, exist_ok=True)
    run_meta = {
        "git_sha": sha, "git_dirty": bool(_git("status", "--porcelain", "--untracked-files=no")),
        "started": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "model": args.model, "proxy": args.proxy, "cases": cases,
        "vector_store": _store_fingerprint(store),
    }
    runs_file = out / "runs.json"  # one entry per invocation, so a rerun of one case keeps the record
    runs = json.loads(runs_file.read_text()) if runs_file.exists() else []
    runs_file.write_text(json.dumps(runs + [{**run_meta, "mode": args.mode}], indent=2))
    for mode in (["full", "rag"] if args.mode == "both" else [args.mode]):
        cmd = [sys.executable, __file__, "--_child", "--mode", mode, "--vector-store", str(store),
               "--model", args.model, "--proxy", args.proxy, "--out", str(out)]
        for c in cases:
            cmd += ["--case", c]
        subprocess.run(cmd, cwd=BACKEND, check=False)
    print(f"Output: {out}")


if __name__ == "__main__":
    main()
