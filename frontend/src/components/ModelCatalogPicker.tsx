import { useState } from 'react';
import { refreshModels, replaceEnabledModels } from '../services/api';
import type {
  EnabledModel, EnabledModels, LLMProvider, ModelSelection, ProviderModelRefresh,
} from '../types';
import Dialog from './ui/Dialog';

interface ModelCatalogPickerProps {
  enabledModels: EnabledModels | null;
  onModelsChange: (provider: LLMProvider, models: EnabledModel[]) => void;
  providerNames: Record<LLMProvider, string>;
}

interface ModelOption extends ModelSelection {
  saved?: EnabledModel;
}

interface ProviderDraft {
  provider: LLMProvider;
  options: ModelOption[];
  selected: Set<string>;
  defaultId: string | null;
  preferredId: string | null;
  lookupError: string | null;
  saveError?: string;
  manualId: string;
}

const button = 'border border-gold text-gold px-3 py-1.5 font-mono text-xs hover:bg-gold/10 disabled:opacity-40';

function initialDraft(
  provider: LLMProvider, saved: EnabledModel[], result?: ProviderModelRefresh,
): ProviderDraft {
  const preferredId = result?.preferred_default ?? null;
  const options = new Map<string, ModelOption>();
  if (preferredId) options.set(preferredId, { model_id: preferredId, source: 'fetched' });
  for (const model of saved) {
    options.set(model.model_id, { model_id: model.model_id, source: model.source, saved: model });
  }
  for (const model_id of result?.model_ids ?? []) {
    if (!options.has(model_id)) options.set(model_id, { model_id, source: 'fetched' });
  }

  const defaultId = preferredId ?? saved.find((model) => model.is_default)?.model_id ?? null;
  const selected = new Set(saved.map((model) => model.model_id));
  if (defaultId) selected.add(defaultId);
  return {
    provider, options: [...options.values()], selected, defaultId, preferredId,
    lookupError: result?.error ?? null, manualId: '',
  };
}

function hasChanges(draft: ProviderDraft) {
  return draft.options.some((model) =>
    draft.selected.has(model.model_id) !== Boolean(model.saved)
    || (draft.defaultId === model.model_id) !== Boolean(model.saved?.is_default),
  );
}

export default function ModelCatalogPicker({
  enabledModels, onModelsChange, providerNames,
}: ModelCatalogPickerProps) {
  const [drafts, setDrafts] = useState<ProviderDraft[] | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [hasConnections, setHasConnections] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleRefresh = async () => {
    setRefreshing(true);
    setError(null);
    const response = await refreshModels();
    setRefreshing(false);
    if (!response.data) {
      setError(response.error?.message ?? 'Could not refresh models.');
      return;
    }

    const results = response.data;
    setHasConnections(Object.keys(results).length > 0);
    const groups: ProviderDraft[] = [];
    for (const provider of Object.keys(providerNames) as LLMProvider[]) {
      const result = results[provider];
      const saved = result?.enabled_models ?? enabledModels?.[provider] ?? [];
      if (result) onModelsChange(provider, saved);
      groups.push(initialDraft(provider, saved, result));
    }
    setDrafts(groups);
  };

  const updateDraft = (provider: LLMProvider, update: (draft: ProviderDraft) => ProviderDraft) => {
    setDrafts((previous) => previous?.map((draft) =>
      draft.provider === provider ? update({ ...draft, saveError: undefined }) : draft,
    ) ?? null);
  };

  const toggleModel = (draft: ProviderDraft, id: string, checked: boolean): ProviderDraft => {
    const selected = new Set(draft.selected);
    if (checked) selected.add(id);
    else selected.delete(id);
    return { ...draft, selected, defaultId: selected.has(draft.defaultId ?? '') ? draft.defaultId : null };
  };

  const addManual = (draft: ProviderDraft): ProviderDraft => {
    const id = draft.manualId.trim();
    if (!id) return draft;
    const options = draft.options.some((model) => model.model_id === id)
      ? draft.options
      : [...draft.options, { model_id: id, source: 'manual' as const }];
    return { ...toggleModel(draft, id, true), options, manualId: '' };
  };

  const handleSave = async () => {
    if (!drafts) return;
    setSaving(true);
    const updated: ProviderDraft[] = [];
    for (const draft of drafts) {
      if (!hasChanges(draft)) {
        updated.push(draft);
        continue;
      }

      const response = await replaceEnabledModels(draft.provider, {
        models: draft.options.filter((model) => draft.selected.has(model.model_id))
          .map(({ model_id, source }) => ({ model_id, source })),
        default_model_id: draft.defaultId,
      });
      if (response.data) {
        onModelsChange(draft.provider, response.data);
        const saved = new Map(response.data.map((model) => [model.model_id, model]));
        updated.push({
          ...draft, saveError: undefined,
          options: draft.options.map((model) => ({ ...model, saved: saved.get(model.model_id) })),
        });
      } else {
        updated.push({ ...draft, saveError: response.error?.message ?? 'Could not save this provider.' });
      }
    }
    setDrafts(updated.some((draft) => draft.saveError) ? updated : null);
    setSaving(false);
  };

  return (
    <div>
      <button type="button" className={button} disabled={refreshing} onClick={handleRefresh}>
        {refreshing ? 'Refreshing…' : 'Refresh models'}
      </button>
      {error && <p role="alert" className="mt-2 text-sm text-rubric">{error}</p>}
      <Dialog
        open={drafts !== null}
        onOpenChange={(open) => { if (!open && !saving) setDrafts(null); }}
        title="Enable models"
        description="Tick the models you want available in Settings and choose a default for each provider."
        width="max-w-2xl"
      >
        {!hasConnections && (
          <p className="mb-3 text-sm text-dim">Connect a provider to fetch its models, or add a model by ID.</p>
        )}
        <div className="space-y-4">
          {drafts?.map((draft) => (
            <fieldset key={draft.provider} disabled={saving} className="border border-border p-3 space-y-3">
              <legend className="px-2 font-caption text-sm text-gold">{providerNames[draft.provider]}</legend>
              {draft.lookupError && <p role="status" className="text-sm text-warning">{draft.lookupError}</p>}
              {draft.options.length > 0 && (
                <ul className="max-h-60 overflow-y-auto space-y-2">
                  {draft.options.map((model) => (
                    <li key={model.model_id} className="text-xs font-mono">
                      <label className="flex items-start gap-2 break-all">
                        <input
                          type="checkbox"
                          className="mt-0.5 accent-gold"
                          checked={draft.selected.has(model.model_id)}
                          onChange={(event) => updateDraft(draft.provider, (current) =>
                            toggleModel(current, model.model_id, event.target.checked),
                          )}
                        />
                        <span>
                          {model.model_id}
                          {model.model_id === draft.preferredId && <span className="ml-2 text-gold">Preferred default</span>}
                          {model.saved?.retired_at && <span className="ml-2 text-warning">Retired</span>}
                        </span>
                      </label>
                      {model.saved?.retired_at && (
                        <p className="ml-5 mt-1 text-warning">
                          {model.saved.used_by.length > 0 && `Used by ${model.saved.used_by.join(', ')}. `}
                          {model.saved.suggested_replacement && `Suggested replacement: ${model.saved.suggested_replacement}`}
                        </p>
                      )}
                    </li>
                  ))}
                </ul>
              )}
              <label className="block text-xs text-dim">
                Provider default
                <select
                  value={draft.defaultId ?? ''}
                  onChange={(event) => updateDraft(draft.provider, (current) => ({
                    ...current, defaultId: event.target.value || null,
                  }))}
                  className="block w-full mt-1 bg-surface border border-border p-2 text-ink font-mono"
                >
                  <option value="">No default</option>
                  {draft.options.filter((model) => draft.selected.has(model.model_id)).map((model) => (
                    <option key={model.model_id} value={model.model_id}>
                      {model.model_id}{model.saved?.retired_at ? ' (retired)' : ''}
                    </option>
                  ))}
                </select>
              </label>
              <form className="flex items-end gap-2" onSubmit={(event) => {
                event.preventDefault();
                updateDraft(draft.provider, addManual);
              }}>
                <label className="grow text-xs text-dim">
                  Add by ID
                  <input
                    value={draft.manualId}
                    maxLength={100}
                    onChange={(event) => updateDraft(draft.provider, (current) => ({
                      ...current, manualId: event.target.value,
                    }))}
                    className="block w-full mt-1 bg-transparent border border-border p-1.5 text-ink font-mono"
                  />
                </label>
                <button type="submit" className={button} disabled={!draft.manualId.trim()}>Add</button>
              </form>
              {draft.saveError && <p role="alert" className="text-sm text-rubric">{draft.saveError}</p>}
            </fieldset>
          ))}
        </div>
        {Boolean(drafts?.length) && (
          <button type="button" className={`${button} mt-4`} onClick={handleSave}
            disabled={saving || !drafts?.some(hasChanges)}>
            {saving ? 'Saving…' : 'Save enabled models'}
          </button>
        )}
      </Dialog>
    </div>
  );
}
