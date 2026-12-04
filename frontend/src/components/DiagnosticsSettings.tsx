/**
 * Diagnostics (Settings § V): RAG debug logging and agent prompt logging. Both are saved and apply at once.
 */

import { useState, useEffect } from 'react';
import ManuscriptToggle from './ui/ManuscriptToggle';
import { getDebugSettings, updateDebugSettings } from '../services/api';
import type { DebugSettings, DebugSettingsUpdate } from '../types';

type Toggle = 'rag_debug_mode' | 'debug_agent_prompts';

export default function DiagnosticsSettings() {
  const [settings, setSettings] = useState<DebugSettings | null>(null);
  const [isSaving, setIsSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    void getDebugSettings().then((response) => {
      if (response.data) setSettings(response.data);
      else setError(response.error?.message ?? 'Failed to load diagnostics settings.');
    });
  }, []);

  const handleToggle = async (field: Toggle) => {
    if (!settings) return;
    setIsSaving(true); setError(null);
    const update: DebugSettingsUpdate = { [field]: !settings[field] };
    const response = await updateDebugSettings(update);
    if (response.data) setSettings(response.data);
    else setError(response.error?.message ?? 'Failed to update settings. Please try again.');
    setIsSaving(false);
  };

  if (!settings) {
    return error
      ? <p role="alert" className="font-caption text-sm text-rubric">{error}</p>
      : <p role="status" className="font-caption text-sm text-dim">Loading…</p>;
  }

  return (
    <div className="space-y-5">
      {error && (
        <div className="border-l-2 border-rubric pl-4 py-1">
          <p role="alert" className="font-caption text-sm text-rubric">{error}</p>
        </div>
      )}
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <div className="font-body text-sm text-ink">RAG Debug Mode</div>
          <div className="font-caption text-xs text-dim mt-0.5">
            Log detailed RAG retrieval information: query strategies, chunk counts, retrieval scores.
            Output in backend terminal.
          </div>
        </div>
        <ManuscriptToggle
          checked={settings.rag_debug_mode}
          onChange={() => handleToggle('rag_debug_mode')}
          disabled={isSaving}
          label="Toggle RAG debug mode"
        />
      </div>
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <div className="font-body text-sm text-ink">Agent Prompt Logging</div>
          <div className="font-caption text-xs text-dim mt-0.5">
            Save complete agent prompts to{' '}
            <code className="font-mono text-quantum">backend/data/agent_prompts/</code>.
            Useful for debugging exact inputs sent to LLMs.
          </div>
        </div>
        <ManuscriptToggle
          checked={settings.debug_agent_prompts}
          onChange={() => handleToggle('debug_agent_prompts')}
          disabled={isSaving}
          label="Toggle agent prompt logging"
        />
      </div>
      <p className="font-caption text-xs text-faint">
        Saved with your settings and applied immediately; no restart needed. Debug logs appear in the backend
        terminal, not here.
      </p>
    </div>
  );
}
