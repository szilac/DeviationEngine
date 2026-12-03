""".devtl carries audio scripts (text only); audio files are not exported."""

from datetime import datetime, timezone
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.db_models import AudioScriptDB, GenerationDB, ScriptPresetDB
from app.services import export_service, import_service


def _script(generation_ids, preset_id=None, status="audio_generated"):
    return AudioScriptDB(
        id=str(uuid4()), generation_ids=generation_ids, title="Documentary", description="d",
        preset_id=preset_id, custom_instructions="Keep it short.", script_content="NARRATOR: The car turned left.",
        script_structure="single_voice", word_count=5, estimated_duration_seconds=3, status=status,
        model_provider="google", model_name="m", created_at=datetime.now(timezone.utc),
        approved_at=datetime.now(timezone.utc), updated_at=datetime.now(timezone.utc),
    )


async def _imported_scripts(db, timeline_id):
    gen_ids = set((await db.execute(
        select(GenerationDB.id).where(GenerationDB.timeline_id == str(timeline_id)))).scalars())
    scripts = (await db.execute(select(AudioScriptDB))).scalars().all()
    return gen_ids, [s for s in scripts if gen_ids & set(s.generation_ids)]


@pytest.mark.asyncio
async def test_scripts_round_trip_against_new_generations(db_session, timeline_with_generation):
    generation_id = timeline_with_generation.generations[0].id
    db_session.add(ScriptPresetDB(id="preset-documentary", name="Documentary Narration", description="d",
                                  script_type="documentary", tone="authoritative", pacing="medium",
                                  voice_count=1, voice_roles={"primary": "narrator"}, style_instructions="s",
                                  prompt_template_name="script_writer/documentary.jinja2", is_system=1,
                                  is_active=1, created_at=datetime.now(timezone.utc),
                                  updated_at=datetime.now(timezone.utc)))
    db_session.add(_script([generation_id], preset_id="preset-documentary"))
    db_session.add(_script([str(uuid4())], status="draft"))  # another timeline's script: not exported
    await db_session.commit()

    data = await export_service.export_timeline_to_json(db_session, timeline_with_generation.id)
    assert len(data["audio_scripts"]) == 1

    new_id = await import_service.import_timeline_from_json(db_session, data)
    gen_ids, scripts = await _imported_scripts(db_session, new_id)
    assert len(scripts) == 1
    script = scripts[0]
    assert script.generation_ids == list(gen_ids)  # points at the imported generation, not the old one
    assert script.script_content == "NARRATOR: The car turned left."
    assert script.preset_id == "preset-documentary"
    assert script.status == "approved"  # no audio file came along; audio can be generated again


@pytest.mark.asyncio
async def test_missing_preset_is_dropped_and_old_files_still_import(db_session, timeline_with_generation):
    db_session.add(_script([timeline_with_generation.generations[0].id], preset_id=None))
    await db_session.commit()
    data = await export_service.export_timeline_to_json(db_session, timeline_with_generation.id)
    data["audio_scripts"][0]["preset_id"] = "custom-preset-elsewhere"
    new_id = await import_service.import_timeline_from_json(db_session, data)
    _, scripts = await _imported_scripts(db_session, new_id)
    assert scripts[0].preset_id is None

    data.pop("audio_scripts")  # a .devtl written before scripts were exported
    older = await import_service.import_timeline_from_json(db_session, data)
    _, scripts = await _imported_scripts(db_session, older)
    assert scripts == []
