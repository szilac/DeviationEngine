"""Library audio-script counts: one grouped query, each script counted once per timeline."""

from datetime import datetime, timezone
from uuid import uuid4

import pytest_asyncio
from sqlalchemy import event

from app.db_models import AudioScriptDB, GenerationDB, TimelineDB

SECTIONS = ["executive_summary", "political_changes", "conflicts_and_wars", "economic_impacts",
            "social_developments", "technological_shifts", "key_figures", "long_term_implications"]


def _timeline(db, generations):
    timeline = TimelineDB(id=str(uuid4()), root_deviation_date="1914-06-28",
                          root_deviation_description="Franz Ferdinand survives", scenario_type="local_deviation")
    db.add(timeline)
    ids = []
    for order in range(1, generations + 1):
        gen = GenerationDB(id=str(uuid4()), timeline_id=timeline.id, generation_order=order,
                           generation_type="initial" if order == 1 else "extension",
                           start_year=(order - 1) * 10, end_year=order * 10, period_years=10,
                           **{s: "x" for s in SECTIONS})
        db.add(gen)
        ids.append(gen.id)
    return timeline.id, ids


def _script(db, generation_ids):
    now = datetime.now(timezone.utc)
    db.add(AudioScriptDB(id=str(uuid4()), generation_ids=generation_ids, title="t", script_content="c",
                         script_structure="single_voice", word_count=1, estimated_duration_seconds=1,
                         status="draft", created_at=now, updated_at=now))


@pytest_asyncio.fixture
async def library(db_session):
    a, (a1, a2) = _timeline(db_session, 2)
    b, (b1,) = _timeline(db_session, 1)
    empty, _ = _timeline(db_session, 0)
    _script(db_session, [a1, a2])       # two generations of one timeline: counts once for A
    _script(db_session, [a1, b1])       # spans two timelines: counts once in each
    _script(db_session, [str(uuid4())])  # no known generation: counts nowhere
    await db_session.commit()
    return {"a": a, "b": b, "empty": empty}


def test_counts(test_client, library):
    counts = {t["id"]: t["audio_script_count"] for t in test_client.get("/api/timelines").json()}
    assert counts == {library["a"]: 2, library["b"]: 1, library["empty"]: 0}


def test_query_count_does_not_grow_with_timelines(test_client, library, db_session, async_engine):
    statements = []
    def listener(conn, cursor, statement, *args):
        # The extra timelines are flushed by this shared session during the request: count reads only.
        if statement.lstrip().upper().startswith("SELECT"):
            statements.append(statement)

    event.listen(async_engine.sync_engine, "before_cursor_execute", listener)
    try:
        test_client.get("/api/timelines")
        few = len(statements)
        for _ in range(5):
            _timeline(db_session, 2)
        statements.clear()
        test_client.get("/api/timelines")
        many = len(statements)
    finally:
        event.remove(async_engine.sync_engine, "before_cursor_execute", listener)
    assert few == many
