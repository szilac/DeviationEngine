"""Validated accumulated world facts and optional report extraction."""
import logging
import re
from datetime import date
from typing import Optional

from app.agents.agent_run import run_agent
from app.models import WorldEntity, WorldStateSnapshot

logger = logging.getLogger(__name__)
ALIASES = {
    'uk': 'united kingdom', 'britain': 'united kingdom',
    'great britain': 'united kingdom', 'ussr': 'soviet union',
    'soviets': 'soviet union', 'usa': 'united states',
    'us': 'united states', 'america': 'united states',
}


def canonical_key(name: str) -> str:
    key = ' '.join(re.sub(r"[.,'\"]", '', name).lower().split())
    return key[4:] if key.startswith('the ') else key


def _nonblank(value: str) -> None:
    if not canonical_key(value):
        raise ValueError('World-state strings must not be blank')


def _identity(entity):
    return entity.type.value, canonical_key(entity.name)


def _resolve(name, entities, entity_type=None):
    key = canonical_key(name)
    candidates = [e for e in entities if entity_type is None or e.type == entity_type]
    exact = [e for e in candidates if canonical_key(e.name) == key]
    matches = exact or [e for e in candidates if ALIASES.get(canonical_key(e.name), canonical_key(e.name)) == ALIASES.get(key, key)]
    if len(matches) > 1:
        raise ValueError(f'Ambiguous world-state name: {name}')
    return matches[0] if matches else None


def reconcile_snapshot(updates: WorldStateSnapshot, prior: Optional[WorldStateSnapshot]) -> WorldStateSnapshot:
    _nonblank(updates.summary)
    if prior and updates.as_of_year < prior.as_of_year:
        raise ValueError('World-state cutoff cannot go backwards')
    entities = {}
    relations = {}
    # Validate prior data too, without mutating the earlier snapshot/ORM JSON.
    if prior:
        checked = reconcile_snapshot(prior, None)
        entities = {_identity(e): e for e in checked.entities}
        relations = {(canonical_key(r.source), canonical_key(r.relation), canonical_key(r.target)): r for r in checked.relations}
    # Exact identities across the entire set take precedence over alias matches.
    roster = list(entities.values())
    for e in updates.entities:
        _nonblank(e.name)
        _nonblank(e.status)
        if e.note is not None:
            _nonblank(e.note)
        if _identity(e) not in {_identity(x) for x in roster}:
            roster.append(e)
    seen = {}
    for e in updates.entities:
        existing = _resolve(e.name, list(entities.values()), e.type)
        # Do not collapse two exact names explicitly present in this update set.
        exact_prior = entities.get(_identity(e))
        if exact_prior:
            existing = exact_prior
        elif existing and any(_identity(x) == _identity(existing) for x in updates.entities):
            existing = None
        updated = e.model_copy(deep=True)
        if existing:
            updated.name = existing.name
            _keep_stored_detail(updated, existing)
        identity = _identity(updated)
        if identity in seen and seen[identity] != updated:
            raise ValueError(f'Conflicting entity updates: {e.name}')
        seen[identity] = updated
    entities.update(seen)
    seen_relations = {}
    for r in updates.relations:
        for text in (r.source, r.relation, r.target):
            _nonblank(text)
        source = _resolve(r.source, entities.values())
        target = _resolve(r.target, entities.values())
        if source is None or target is None:
            raise ValueError('Dangling world-state relationship')
        updated = r.model_copy(update={'source': source.name, 'target': target.name}, deep=True)
        identity = (canonical_key(source.name), canonical_key(r.relation), canonical_key(target.name))
        if identity in seen_relations and seen_relations[identity].active != r.active:
            raise ValueError('Conflicting relationship updates')
        if identity in relations:
            updated.relation = relations[identity].relation
        seen_relations[identity] = updated
    relations.update(seen_relations)
    # ponytail: retain accumulated facts without pruning; measure prompt growth before adding archival/compaction.
    return WorldStateSnapshot(
        as_of_year=updates.as_of_year, summary=updates.summary,
        entities=sorted(entities.values(), key=lambda e: (e.type.value, e.name)),
        relations=sorted(relations.values(), key=lambda r: (r.source, r.relation, r.target)),
    )


def previous_snapshot(timeline) -> Optional[WorldStateSnapshot]:
    """Most recent valid snapshot, so one failed extraction does not erase earlier facts."""
    root = timeline.root_deviation_date
    root = date.fromisoformat(root) if isinstance(root, str) else root
    for generation in sorted(timeline.generations, key=lambda g: g.generation_order, reverse=True):
        if getattr(generation, 'world_state_snapshot', None) is None:
            logger.info('No world-state snapshot on generation %s; trying an earlier one', generation.generation_order)
            continue
        try:
            snapshot = WorldStateSnapshot.model_validate(generation.world_state_snapshot)
            if snapshot.as_of_year != root.year + generation.end_year:
                raise ValueError('Stored snapshot cutoff does not match generation')
            return reconcile_snapshot(snapshot, None)
        except (ValueError, TypeError):
            logger.warning('Invalid world-state snapshot on generation %s; trying an earlier one',
                           generation.generation_order, exc_info=True)
    logger.info('Structured carry-over unavailable: no valid world-state snapshot')
    return None


EXTRACTION_TIMEOUT_SECONDS = 300.0
REPORT_SECTIONS = (
    'executive_summary', 'political_changes', 'conflicts_and_wars',
    'economic_impacts', 'social_developments', 'technological_shifts',
    'key_figures', 'long_term_implications',
)


async def extract_world_state(report_sections: dict, scenario_type: str, start_year: int,
                              end_year: int, prior: Optional[WorldStateSnapshot], model) -> WorldStateSnapshot:
    from pydantic_ai import Agent, ModelRetry
    from app.prompt_templates import render_prompt

    system_prompt = render_prompt('world_state_extractor/system.jinja2')
    user_prompt = render_prompt(
        'world_state_extractor/user.jinja2', report_sections=report_sections,
        scenario_type=scenario_type, start_year=start_year, end_year=end_year,
        prior_view=compact_view(prior) if prior else None,
    )
    agent = Agent(model=model, system_prompt=system_prompt, output_type=WorldStateSnapshot, retries=2)

    # Validate inside the run so the model gets the error back and can correct its output.
    @agent.output_validator
    def validate(updates: WorldStateSnapshot) -> WorldStateSnapshot:
        try:
            if updates.as_of_year != end_year:
                raise ValueError(f'as_of_year must be {end_year}')
            return reconcile_snapshot(updates, prior)
        except ValueError as e:
            raise ModelRetry(f'Invalid world-state snapshot: {e}') from e

    return await run_agent(agent, user_prompt)


async def try_extract_world_state(structured_report, scenario_type: str, root_year: int,
                                  prior: Optional[WorldStateSnapshot], db_session) -> Optional[dict]:
    import asyncio
    from app.models import AgentType
    from app.services import llm_service

    if db_session is None:
        return None

    async def run_extraction():
        model = await llm_service.resolve_model(db_session, AgentType.WORLD_STATE_EXTRACTOR)
        snapshot = await extract_world_state(
            {key: getattr(structured_report, key) for key in REPORT_SECTIONS},
            scenario_type, root_year + structured_report.start_year,
            root_year + structured_report.end_year, prior, model,
        )
        return snapshot.model_dump(mode='json')

    try:
        return await asyncio.wait_for(run_extraction(), timeout=EXTRACTION_TIMEOUT_SECONDS)
    except asyncio.TimeoutError:
        logger.warning('World-state extraction timed out; continuing without snapshot')
        return None
    except Exception:
        logger.warning('World-state extraction failed; continuing without snapshot', exc_info=True)
        return None


STATUS_CHARS = 120
NOTE_CHARS = 200
ENDED_STATUS_CHARS = 40
# A sentence ends at . ! or ? before whitespace and a capital letter, unless the period closes
# an abbreviation: a single letter ("U.S.") or a common title, place or date word ("St.", "Gen.").
_SENTENCE_END = re.compile(r'[.!?](?=\s+[A-Z])')
_ABBREVIATIONS = {
    'mr', 'mrs', 'ms', 'dr', 'st', 'gen', 'adm', 'col', 'lt', 'capt', 'maj', 'sgt', 'cmdr', 'gov',
    'sen', 'rep', 'pres', 'prof', 'rev', 'hon', 'jr', 'sr', 'no', 'mt', 'ft', 'jan', 'feb', 'mar',
    'apr', 'jun', 'jul', 'aug', 'sep', 'sept', 'oct', 'nov', 'dec', 'inc', 'co', 'ltd', 'corp',
    'bros', 'vs', 'etc', 'approx', 'dept', 'est',
}


def _first_sentence_end(text: str) -> Optional[int]:
    for match in _SENTENCE_END.finditer(text):
        word = re.search(r'(\w+)$', text[:match.start()])
        if match.group() == '.' and word and (len(word.group(1)) == 1 or word.group(1).lower() in _ABBREVIATIONS):
            continue
        return match.end()
    return None


def trim_text(text: str, limit: int) -> str:
    """First sentence of text, cut at a word boundary with '…' if still over limit."""
    text = ' '.join(text.split())
    end = _first_sentence_end(text)
    if end:
        text = text[:end]
    if len(text) <= limit:
        return text
    cut = text.rfind(' ', 0, limit)
    return (text[:cut] if cut > 0 else text[:limit]).rstrip(' ,;:') + '…'


def _keep_stored_detail(updated: WorldEntity, prior: WorldEntity) -> None:
    """The extractor sees prior entries trimmed; echoing what it was shown, or omitting the note or
    the ended flag, must not overwrite the full stored text or revive an ended entity."""
    if updated.status in (trim_text(prior.status, STATUS_CHARS), trim_text(prior.status, ENDED_STATUS_CHARS)):
        updated.status = prior.status
    if updated.note is None or (prior.note and updated.note == trim_text(prior.note, NOTE_CHARS)):
        updated.note = prior.note
    if updated.ended is None:
        updated.ended = prior.ended


def compact_view(snapshot: WorldStateSnapshot) -> dict:
    """Prompt-ready view: trimmed current facts, and ended/former facts in short form.

    Stored snapshots are never changed; only what goes into prompts is compacted.
    """
    current, ended = [], []
    for e in snapshot.entities:
        if e.ended:
            ended.append({'name': e.name, 'type': e.type.value,
                          'status': trim_text(e.status, ENDED_STATUS_CHARS)})
        else:
            current.append({'name': e.name, 'type': e.type.value,
                            'status': trim_text(e.status, STATUS_CHARS),
                            'note': trim_text(e.note, NOTE_CHARS) if e.note else None})
    return {
        'as_of_year': snapshot.as_of_year, 'summary': snapshot.summary,
        'current': current, 'relations': [r for r in snapshot.relations if r.active],
        'ended': ended, 'former': [r for r in snapshot.relations if not r.active],
    }


def render_world_state_constraints(snapshot: Optional[WorldStateSnapshot]) -> str:
    from app.prompt_templates import render_prompt
    if snapshot is None:
        return ''
    return render_prompt('_world_state_constraints.jinja2', view=compact_view(reconcile_snapshot(snapshot, None)))
