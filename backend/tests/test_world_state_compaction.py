import pytest

from app.models import WorldEntity, WorldRelation, WorldStateSnapshot
from app.agents.world_state_extractor_agent import (compact_view, extract_world_state, reconcile_snapshot,
                                                    render_world_state_constraints, trim_text)
from app.prompt_templates import render_prompt
from tests.test_world_state import entity, state


def test_entity_ended_defaults_unset_and_old_json_loads():
    # None = "not stated": old snapshots load, render as current, and updates that omit it inherit.
    assert WorldEntity.model_validate({'name': 'Alice', 'type': 'person', 'status': 'alive'}).ended is None


def test_trim_keeps_first_sentence_and_abbreviations():
    assert trim_text('Led by the U.S. Navy since 1902. Later expanded.', 120) == 'Led by the U.S. Navy since 1902.'


def test_trim_cuts_long_unpunctuated_text_at_word_boundary():
    out = trim_text('word ' * 60, 120)
    assert len(out) <= 121 and out.endswith('…') and not out[:-1].endswith('wor')


def test_constraints_put_ended_and_inactive_in_compact_section():
    snap = state(1930,
                 [entity('Alice', status='Deceased in 1925 after a long illness. She had led the party for decades.'),
                  entity('UK', 'nation', status='active')],
                 [WorldRelation(source='Alice', relation='leads', target='UK', active=False)])
    snap.entities[0].ended = True
    text = render_world_state_constraints(snap)
    assert 'Ended or former' in text
    assert '- Alice [person] (Deceased in 1925 after a long illness.)' in text  # 38 chars, under the 40 cap
    assert 'formerly: Alice — leads → UK' in text
    assert 'She had led the party' not in text
    assert '- UK [nation]: active' in text


def test_ended_entity_with_active_relation_keeps_relation_current():
    snap = state(1930, [entity('Alice'), entity('UK', 'nation', status='active')],
                 [WorldRelation(source='Alice', relation='founded', target='UK')])
    snap.entities[0].ended = True
    text = render_world_state_constraints(snap)
    assert '- Alice — founded → UK [active]' in text


def test_no_ended_section_when_nothing_ended():
    text = render_world_state_constraints(state(1930, [entity('UK', 'nation', status='active')]))
    assert 'Ended or former' not in text


def test_old_snapshot_renders_all_entities_as_current():
    old = WorldStateSnapshot.model_validate({'as_of_year': 1930, 'summary': 'S',
                                             'entities': [{'name': 'Alice', 'type': 'person', 'status': 'deceased'}]})
    assert '- Alice [person]: deceased' in render_world_state_constraints(old)


def test_reconcile_keeps_ended_flag():
    prior = state(entities=[entity()])
    prior.entities[0].ended = True
    assert reconcile_snapshot(state(1930), prior).entities[0].ended is True


def test_extractor_prompt_uses_compact_text_not_json():
    prior = state(1920, [entity('Alice', status='alive. ' + 'x' * 400)])
    prompt = render_prompt('world_state_extractor/user.jinja2', report_sections={'executive_summary': 'R'},
                           scenario_type='local_deviation', start_year=1920, end_year=1930,
                           prior_view=compact_view(prior))
    assert '"entities"' not in prompt and '- Alice [person]: alive.' in prompt and 'x' * 300 not in prompt


def test_extractor_instructions_cover_ended_and_brevity():
    system = render_prompt('world_state_extractor/system.jinja2')
    assert 'ended' in system and '12 words' in system and 'one sentence' in system


@pytest.mark.asyncio
async def test_extraction_with_text_prior_still_reconciles():
    from pydantic_ai.models.test import TestModel
    prior = state(1920, [entity('Alice', status='alive')])
    update = state(1930, [entity('alice', status='deceased')])
    update.entities[0].ended = True
    out = await extract_world_state({'executive_summary': 'Alice died.'}, 'local_deviation', 1920, 1930, prior,
                                    TestModel(custom_output_args=update.model_dump(mode='json')))
    assert [(e.name, e.ended) for e in out.entities] == [('Alice', True)]


def test_each_entity_and_relation_on_its_own_line():
    snap = state(1930, [WorldEntity(name='A', type='person', status='alive', note='n1'),
                        WorldEntity(name='C', type='person', status='ok', note='n2')],
                 [WorldRelation(source='A', relation='knows', target='C')])
    for text in (render_world_state_constraints(snap),
                 render_prompt('world_state_extractor/user.jinja2', report_sections={'executive_summary': 'R'},
                               scenario_type='local_deviation', start_year=1930, end_year=1940,
                               prior_view=compact_view(snap))):
        lines = text.splitlines()
        assert '- A [person]: alive; n1' in lines
        assert '- C [person]: ok; n2' in lines
        assert '- A — knows → C [active]' in lines


@pytest.mark.parametrize('text, expected', [
    ('Rules from St. Petersburg. Czar remains.', 'Rules from St. Petersburg.'),
    ('Commanded by Gen. Patton until 1945. Retired.', 'Commanded by Gen. Patton until 1945.'),
    ('Mr. Smith leads the party. More.', 'Mr. Smith leads the party.'),
    ('Founded by Dr. Jones in 1910.', 'Founded by Dr. Jones in 1910.'),
])
def test_trim_keeps_common_abbreviations(text, expected):
    assert trim_text(text, 120) == expected


def test_reemitting_shown_text_keeps_full_stored_text():
    long_status = 'Rules the northern provinces after the 1921 settlement with the coastal cities and the army. ' * 2
    prior = state(1920, [WorldEntity(name='Alice', type='person', status=long_status.strip(),
                                     note='Built the rail league. Later feuded with the navy.')])
    shown = compact_view(prior)['current'][0]
    update = state(1930, [WorldEntity(name='Alice', type='person', status=shown['status'], ended=True)])
    merged = reconcile_snapshot(update, prior).entities[0]
    assert merged.status == long_status.strip()
    assert merged.note == 'Built the rail league. Later feuded with the navy.'
    assert merged.ended is True


def test_omitted_ended_keeps_prior_flag_and_explicit_false_revives():
    prior = state(1920, [WorldEntity(name='Alice', type='person', status='deceased', ended=True)])
    omitted = WorldStateSnapshot.model_validate({'as_of_year': 1930, 'summary': 'S',
        'entities': [{'name': 'Alice', 'type': 'person', 'status': 'remembered as a martyr'}]})
    assert reconcile_snapshot(omitted, prior).entities[0].ended is True
    revived = state(1930, [WorldEntity(name='Alice', type='person', status='returned from exile', ended=False)])
    assert reconcile_snapshot(revived, prior).entities[0].ended is False
