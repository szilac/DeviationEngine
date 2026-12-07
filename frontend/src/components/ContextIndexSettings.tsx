/**
 * Context & Index (Settings § II): the default context mode and the Smart Search index.
 */

import { useState, useEffect } from 'react';
import { useCapabilities } from '../hooks/useCapabilities';
import CapabilityNotice from './CapabilityNotice';
import ManuscriptToggle from './ui/ManuscriptToggle';
import { CAPABILITIES_CHANGED, updateDebugSettings, startIndexRebuild, setIndexAutoUpdate } from '../services/api';
import type { ContextMode, RagStatus } from '../types';

function describeIndex(rag: RagStatus): string {
  switch (rag.state) {
    case 'missing': return 'Not built yet.';
    case 'fresh': return `Up to date (${rag.chunks} chunks).`;
    case 'stale': return `Out of date: ${rag.new?.length ?? 0} new, ${rag.changed?.length ?? 0} changed, ${rag.removed?.length ?? 0} removed. `
      + 'Smart Search still uses it.';
    case 'incompatible': return `${rag.reason ?? 'Built with different settings.'} It must be rebuilt from scratch.`;
    case 'rebuilding': return rag.progress
      ? `Rebuilding: ${rag.progress.done} of ${rag.progress.total} files${rag.progress.current ? ` (${rag.progress.current})` : ''}.`
      : 'Rebuilding.';
    case 'disabled': return 'The vector store is disabled.';
    default: return rag.state;
  }
}

function SmartSearchIndex({ rag, onRebuild, onAutoUpdate }: {
  rag: RagStatus;
  onRebuild: () => void;
  onAutoUpdate: () => void;
}) {
  return (
    <div className="space-y-3">
      <p className="rubric-label">Smart Search Index</p>
      <p role="status" className="font-caption text-sm text-dim">{describeIndex(rag)}</p>
      {rag.last_error && (
        <p role="alert" className="font-caption text-xs text-rubric">
          The last rebuild stopped: {rag.last_error}. Finished files are kept; rebuild again to resume.
        </p>
      )}
      <button
        type="button"
        onClick={onRebuild}
        disabled={rag.state === 'rebuilding' || rag.state === 'disabled'}
        className="px-5 py-2.5 border border-border text-dim hover:border-gold-dim hover:text-ink
                   font-mono text-xs tracking-widest uppercase transition-colors disabled:opacity-40"
      >
        {rag.state === 'rebuilding' ? 'Rebuilding…' : 'Rebuild index'}
      </button>
      <div className="flex items-start justify-between gap-4 pt-2">
        <div className="min-w-0">
          <div className="font-body text-sm text-ink">Update the index automatically</div>
          <div className="font-caption text-xs text-dim mt-0.5">
            After startup, rebuild in the background when the index is missing or out of date and Google is connected.
            Uses embedding requests from your Gemini quota.
          </div>
        </div>
        <ManuscriptToggle
          checked={rag.auto_update ?? false}
          onChange={onAutoUpdate}
          label="Toggle automatic index update"
        />
      </div>
    </div>
  );
}

export default function ContextIndexSettings() {
  const { capabilities } = useCapabilities();
  const [isSaving, setIsSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [successMessage, setSuccessMessage] = useState<string | null>(null);

  const rebuilding = capabilities?.rag.state === 'rebuilding';
  useEffect(() => {
    if (!rebuilding) return;
    const timer = window.setInterval(() => window.dispatchEvent(new Event(CAPABILITIES_CHANGED)), 3000);
    return () => window.clearInterval(timer);
  }, [rebuilding]);

  const handleModeChange = async (mode: ContextMode) => {
    setIsSaving(true); setError(null); setSuccessMessage(null);
    try {
      const response = await updateDebugSettings({ context_retrieval_mode: mode });
      if (response.error) {
        setError(response.error.message);
      } else if (response.data) {
        setSuccessMessage('Default context mode saved');
        setTimeout(() => setSuccessMessage(null), 3000);
      }
    } catch {
      setError('Failed to update mode. Please try again.');
    } finally {
      setIsSaving(false);
    }
  };

  const handleRebuildIndex = async () => {
    setError(null);
    const response = await startIndexRebuild();
    // A missing Google connection opens the Connect dialog instead of showing an error here.
    if (response.error && response.error.code !== 'not_connected') setError(response.error.message);
  };

  const handleAutoUpdate = async () => {
    if (!capabilities) return;
    setError(null);
    const response = await setIndexAutoUpdate(!capabilities.rag.auto_update);
    if (response.error) setError(response.error.message);
  };

  return (
    <div className="space-y-8">
      {successMessage && (
        <div className="border-l-2 border-success pl-4 py-1">
          <p className="font-caption text-sm text-success">{successMessage}</p>
        </div>
      )}
      {error && (
        <div className="border-l-2 border-rubric pl-4 py-1">
          <p role="alert" className="font-caption text-sm text-rubric">{error}</p>
        </div>
      )}

      {/* Context Retrieval Mode */}
      <div className="space-y-3">
        <p className="rubric-label">Default Context Mode for New Timelines</p>
        <p className="font-caption text-sm text-dim">
          Saved here and used whenever a form does not choose a mode.
          {capabilities?.context.source === 'env' && ' Currently taken from the CONTEXT_RETRIEVAL_MODE environment variable.'}
          {capabilities?.context.source === 'default' && ' Nothing saved yet: Full Context is the default.'}
        </p>
        <div className="grid grid-cols-3 gap-3">
          {([
            ['auto', 'Auto', 'Smart Search when available, otherwise Full Context (the report says which)'],
            ['rag', 'Smart Search', 'AI finds the most relevant context (far fewer tokens); fails with an error when it cannot run'],
            ['full', 'Full Context', 'Loads all historical data from the period; nothing to set up'],
          ] as const).map(([mode, title, description]) => {
            const isActive = capabilities?.context.configured === mode;
            return (
              <button
                key={mode}
                onClick={() => handleModeChange(mode)}
                disabled={isSaving}
                className={`p-4 border text-left transition-colors
                  ${isActive
                    ? 'border-gold bg-gold/5'
                    : 'border-border bg-transparent hover:bg-overlay'
                  }
                  ${isSaving ? 'opacity-50 cursor-not-allowed' : 'cursor-pointer'}`}
              >
                <div className={`font-mono text-xs tracking-widest uppercase mb-1.5
                  ${isActive ? 'text-gold' : 'text-dim'}`}>
                  {title}
                </div>
                <div className="font-caption text-xs text-dim">{description}</div>
              </button>
            );
          })}
        </div>
        {capabilities?.embeddings.reason && (
          <CapabilityNotice reason={`Embeddings: ${capabilities.embeddings.reason}`} setup={{ provider: 'google' }} />
        )}
        {capabilities?.rag.state === 'disabled' && (
          <p className="font-caption text-xs text-warning">
            The vector store is turned off by the VECTOR_STORE_ENABLED environment setting. Set it to true
            and restart the app to use Smart Search.
          </p>
        )}
        {capabilities?.corpus.reason && (
          <p className="font-caption text-xs text-warning">
            {capabilities.corpus.reason} Restore the bundled files in <code>backend/resources/ground_truth/</code> and restart the app.
          </p>
        )}
        {capabilities?.spacy.reason && (
          <p className="font-caption text-xs text-warning">
            {capabilities.spacy.reason} Run the installer again to add the spaCy language model, then restart the app.
          </p>
        )}
      </div>

      <div className="double-rule" />

      {capabilities && <SmartSearchIndex rag={capabilities.rag} onRebuild={handleRebuildIndex} onAutoUpdate={handleAutoUpdate} />}
    </div>
  );
}
