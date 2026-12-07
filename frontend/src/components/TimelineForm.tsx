/**
 * Timeline Form
 *
 * One screen for creating a timeline and for extending one. The two modes share the
 * narrative settings, the "Review key events first" choice and the context mode; they
 * differ only in what the timeline itself needs (a deviation, or a parent and more years).
 */

import React, { useState } from 'react';
import type {
  ContextMode, Timeline, TimelineCreationRequest, TimelineExtensionRequest,
} from '../types';
import { ScenarioType, NarrativeMode } from '../types';
import type { ScenarioExample } from '../data/scenarioExamples';
import { useCapabilities } from '../hooks/useCapabilities';
import { useContextMode } from '../hooks/useContextMode';
import CapabilityNotice from './CapabilityNotice';
import ContextModeSelector from './ContextModeSelector';
import ScenarioTypePicker from './wizard/ScenarioTypePicker';
import ScenarioExamplePicker from './wizard/ScenarioExamplePicker';
import DeviationInputs from './wizard/DeviationInputs';
import NarrativeModeSelector from './wizard/NarrativeModeSelector';

const LIMITS = {
  descriptionMin: 10,
  descriptionMax: 1500,
  yearsMin: 1,
  yearsMax: 50,
  additionalYearsMax: 30,
  additionalContextMax: 2000,
  povMin: 10,
  povMax: 500,
} as const;

type FormProps =
  | { mode: 'create'; onSubmit: (request: TimelineCreationRequest, review: boolean) => void }
  | { mode: 'extend'; timeline: Timeline; onSubmit: (request: TimelineExtensionRequest, review: boolean) => void };

type TimelineFormProps = FormProps & { isLoading: boolean };

interface Errors {
  date?: string;
  description?: string;
  years?: string;
  pov?: string;
}

const sectionLabel = 'font-mono text-[9px] tracking-widest uppercase text-dim';

function currentEndYear(timeline: Timeline): { simulated: number; endYear: number } {
  const simulated = timeline.generations.length > 0
    ? Math.max(...timeline.generations.map(generation => generation.end_year))
    : 0;
  const deviationYear = new Date(timeline.root_deviation_date).getFullYear();
  return { simulated, endYear: deviationYear + simulated };
}

const TimelineForm: React.FC<TimelineFormProps> = (props) => {
  const { isLoading } = props;
  const isExtend = props.mode === 'extend';

  const [scenarioType, setScenarioType] = useState<ScenarioType>(ScenarioType.LOCAL_DEVIATION);
  const [selectedExample, setSelectedExample] = useState('custom');
  const [date, setDate] = useState('');
  const [description, setDescription] = useState('');
  const [years, setYears] = useState(5);
  const [additionalContext, setAdditionalContext] = useState('');
  const [narrativeMode, setNarrativeMode] = useState<NarrativeMode>(NarrativeMode.BASIC);
  const [customPov, setCustomPov] = useState('');
  const [review, setReview] = useState(false);
  const [showErrors, setShowErrors] = useState(false);

  const { capabilities, capabilitiesError } = useCapabilities();
  const dateRange = capabilities?.date_range;
  const corpus = capabilities?.corpus;
  const { mode: contextMode, setMode: setContextMode, blocked: smartSearchBlocked } = useContextMode();

  const yearsMax = isExtend ? LIMITS.additionalYearsMax : LIMITS.yearsMax;
  const customPovSelected = narrativeMode === NarrativeMode.ADVANCED_CUSTOM_POV;

  // Out-of-limit values are flagged as soon as they exist; "required" waits for a submit attempt.
  const errors: Errors = {};
  if (!isExtend) {
    if (!date) {
      if (showErrors) errors.date = 'Deviation date is required';
    } else if (dateRange && (date < dateRange.min || date > dateRange.max)) {
      errors.date = `Date must be between ${dateRange.min} and ${dateRange.max}`;
    }
    if (!description) {
      if (showErrors) errors.description = 'Deviation description is required';
    } else if (description.length < LIMITS.descriptionMin) {
      errors.description = `Description must be at least ${LIMITS.descriptionMin} characters`;
    } else if (description.length > LIMITS.descriptionMax) {
      errors.description = `Description must not exceed ${LIMITS.descriptionMax} characters`;
    }
  }
  if (!Number.isInteger(years) || years < LIMITS.yearsMin || years > yearsMax) {
    errors.years = `${isExtend ? 'Additional years' : 'Simulation years'} must be between ${LIMITS.yearsMin} and ${yearsMax}`;
  }
  if (customPovSelected) {
    const length = customPov.trim().length;
    if (length === 0) {
      if (showErrors) errors.pov = 'Custom perspective is required for this narrative mode';
    } else if (length < LIMITS.povMin || length > LIMITS.povMax) {
      errors.pov = `Custom perspective must be between ${LIMITS.povMin} and ${LIMITS.povMax} characters`;
    }
  }

  const valid = (): boolean => {
    if (!isExtend && (!date || !description)) return false;
    if (customPovSelected && !customPov.trim()) return false;
    return Object.keys(errors).length === 0;
  };

  // Creating needs the historical corpus and the date limits; extending reads neither.
  const gateBlocked = !!smartSearchBlocked || (!isExtend && (corpus?.ok !== true || !dateRange));

  const handleScenarioTypeChange = (next: ScenarioType) => {
    // Nothing the user typed is erased. The example picker only changes what it offers.
    setScenarioType(next);
    setSelectedExample('custom');
  };

  const handleExampleSelect = (example: ScenarioExample | 'custom') => {
    if (example === 'custom') {
      setSelectedExample('custom');
      return;
    }
    setSelectedExample(example.id);
    setDate(example.date);
    setDescription(example.description);
    setYears(example.years);
  };

  const handleSubmit = (event: React.FormEvent) => {
    event.preventDefault();
    if (isLoading || gateBlocked) return;
    if (!valid()) { setShowErrors(true); return; }

    const narrative = {
      narrative_mode: narrativeMode,
      narrative_custom_pov: customPovSelected ? customPov.trim() : undefined,
      context_mode: contextMode as ContextMode | undefined,
    };
    if (props.mode === 'extend') {
      props.onSubmit({
        timeline_id: props.timeline.id,
        additional_years: years,
        additional_context: additionalContext.trim() || undefined,
        ...narrative,
      }, review);
    } else {
      props.onSubmit({
        deviation_date: date,
        deviation_description: description,
        simulation_years: years,
        scenario_type: scenarioType,
        ...narrative,
      }, review);
    }
  };

  const submitLabel = review
    ? 'Draft key events'
    : isExtend ? 'Extend timeline' : 'Generate timeline';
  const busyLabel = review ? 'Drafting key events…' : isExtend ? 'Extending timeline…' : 'Generating timeline…';

  const parent = props.mode === 'extend' ? currentEndYear(props.timeline) : null;

  return (
    <form onSubmit={handleSubmit} noValidate className="w-full max-w-4xl mx-auto space-y-6" aria-label={isExtend ? 'Extend timeline' : 'Create timeline'}>
      <div className="space-y-2">
        {capabilitiesError && <p role="alert" className="font-caption text-xs text-rubric">{capabilitiesError}</p>}
        {!isExtend && corpus?.reason && (
          <CapabilityNotice reason={corpus.reason} setup={{ to: '/settings#context' }} />
        )}
      </div>

      <div className="bg-parchment border border-border p-8 corner-brackets space-y-8">
        {props.mode === 'create' ? (
          <>
            <ScenarioTypePicker value={scenarioType} onChange={handleScenarioTypeChange} />
            <ScenarioExamplePicker
              scenarioType={scenarioType}
              selectedId={selectedExample}
              onSelect={handleExampleSelect}
            />
            <DeviationInputs
              dateRange={dateRange}
              deviationDate={date}
              deviationDescription={description}
              simulationYears={years}
              onDateChange={setDate}
              onDescriptionChange={setDescription}
              onYearsChange={setYears}
              errors={{ date: errors.date, description: errors.description }}
            />
            {errors.years && <p role="alert" className="font-mono text-[10px] text-rubric">{errors.years}</p>}
          </>
        ) : (
          <>
            <section aria-label="Timeline being extended" className="border border-border bg-surface/40 p-4 space-y-1">
              <p className={sectionLabel}>Extending</p>
              <h2 className="font-display text-lg text-ink">
                {props.timeline.timeline_name || 'Unnamed Timeline'}
              </h2>
              <p className="font-body text-sm text-dim line-clamp-3">{props.timeline.root_deviation_description}</p>
              <p className="font-mono text-[10px] text-faint">
                Starts {props.timeline.root_deviation_date} · ends {parent!.endYear} · {parent!.simulated} years
                simulated · {props.timeline.generations.length}{' '}
                {props.timeline.generations.length === 1 ? 'chronicle' : 'chronicles'}
              </p>
            </section>

            <section aria-label="Additional years" className="space-y-2">
              <div className="flex items-center justify-between">
                <label htmlFor="additional-years" className={sectionLabel}>
                  Additional years —{' '}
                  <span className="text-gold">{Number.isFinite(years) ? years : '?'} years</span>
                </label>
                <input
                  id="additional-years-number"
                  aria-label="Additional years (number)"
                  type="number"
                  min={LIMITS.yearsMin}
                  max={LIMITS.additionalYearsMax}
                  value={years}
                  onChange={(event) => setYears(Number(event.target.value))}
                  className="w-14 bg-transparent border-b border-border text-center font-mono text-[10px] text-gold focus:outline-none focus:border-gold-dim"
                />
              </div>
              <input
                id="additional-years"
                type="range"
                min={LIMITS.yearsMin}
                max={LIMITS.additionalYearsMax}
                value={Math.min(Math.max(years, LIMITS.yearsMin), LIMITS.additionalYearsMax)}
                onChange={(event) => setYears(Number(event.target.value))}
                className="w-full cursor-pointer accent-[var(--color-gold)]"
              />
              <p className="font-mono text-[10px] text-faint" data-testid="computed-end-year">
                {parent!.endYear} → <span className="text-gold">{parent!.endYear + (Number.isFinite(years) ? years : 0)}</span>
                {' '}(new end year)
              </p>
              {errors.years && <p role="alert" className="font-mono text-[10px] text-rubric">{errors.years}</p>}
            </section>

            <section aria-label="Additional context" className="space-y-1.5">
              <label htmlFor="additional-context" className={sectionLabel}>
                Additional context <span className="text-faint normal-case">(optional)</span>
              </label>
              <textarea
                id="additional-context"
                value={additionalContext}
                onChange={(event) => setAdditionalContext(event.target.value)}
                rows={4}
                maxLength={LIMITS.additionalContextMax}
                placeholder="Circumstances or events to consider during the extension…"
                className="w-full bg-vellum border border-border text-ink px-3 py-2.5 font-body text-sm placeholder:text-faint focus:outline-none focus:border-gold transition-colors resize-none"
              />
              <div className="flex justify-between font-mono text-[9px] text-faint">
                <span>Leave blank to extend from the existing timeline only</span>
                <span>{additionalContext.length}/{LIMITS.additionalContextMax}</span>
              </div>
            </section>
          </>
        )}

        <NarrativeModeSelector
          narrativeMode={narrativeMode}
          customPov={customPov}
          onModeChange={setNarrativeMode}
          onCustomPovChange={setCustomPov}
          error={errors.pov}
        />
      </div>

      <label className="flex items-start gap-3 cursor-pointer border border-border bg-surface/20 p-4">
        <input
          type="checkbox"
          checked={review}
          onChange={(event) => setReview(event.target.checked)}
          disabled={isLoading}
          className="mt-0.5 w-4 h-4 accent-[var(--color-gold)]"
        />
        <span>
          <span className="block font-mono text-[10px] tracking-widest uppercase text-ink">Review key events first</span>
          <span className="block font-caption text-xs text-dim mt-0.5">
            {review
              ? 'Drafts the key events so you can edit and approve them before the full report.'
              : 'Generates the full report directly — faster, no review step.'}
          </span>
        </span>
      </label>

      <details className="border border-border bg-surface/20 p-4" open={contextMode === 'rag' && !!smartSearchBlocked}>
        <summary className="font-mono text-[10px] tracking-widest uppercase text-dim cursor-pointer">
          Advanced: context mode
        </summary>
        <div className="mt-3">
          <ContextModeSelector
            name={isExtend ? 'extend-context-mode' : 'create-context-mode'}
            value={contextMode}
            onChange={setContextMode}
            disabled={isLoading}
          />
        </div>
      </details>

      {showErrors && Object.keys(errors).length > 0 && (
        <p role="alert" className="font-caption text-xs text-rubric">Fix the highlighted fields to continue.</p>
      )}

      <div className="flex justify-end">
        <button
          type="submit"
          disabled={isLoading || gateBlocked}
          className="px-6 py-2.5 font-mono text-[10px] tracking-widest uppercase border border-gold text-gold hover:bg-gold/10 transition-all disabled:opacity-50 disabled:cursor-not-allowed flex items-center gap-2"
        >
          {isLoading && <span className="w-3 h-3 border border-gold border-t-transparent animate-spin" />}
          {isLoading ? busyLabel : submitLabel}
        </button>
      </div>
    </form>
  );
};

export default TimelineForm;
