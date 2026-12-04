/**
 * Debug Settings Manager Component.
 *
 * Provides UI controls for managing debug settings including RAG debug mode,
 * agent prompt logging, and the default context mode (Auto / Smart Search / Full Context).
 */

import { useState, useEffect } from 'react';
import { useCapabilities } from '../hooks/useCapabilities';
import CapabilityNotice from './CapabilityNotice';
import {
  CAPABILITIES_CHANGED, getDebugSettings, updateDebugSettings, purgeAllData, clearSavedConnections,
  startIndexRebuild, setIndexAutoUpdate,
} from '../services/api';
import type { ContextMode, DebugSettings, DebugSettingsUpdate, PurgeDataResponse, ConnectionProvider, RagStatus } from '../types';

interface DebugSettingsManagerProps {
  isLoading?: boolean;
}

const ManuscriptToggle = ({
  checked,
  onChange,
  disabled,
  label,
}: {
  checked: boolean;
  onChange: () => void;
  disabled?: boolean;
  label: string;
}) => (
  <button
    type="button"
    onClick={onChange}
    disabled={disabled}
    aria-label={label}
    className={`relative w-10 h-5 border transition-colors shrink-0
      ${checked ? 'border-gold bg-gold/10' : 'border-border bg-transparent'}
      ${disabled ? 'opacity-50 cursor-not-allowed' : 'cursor-pointer'}`}
  >
    <span
      className={`absolute top-1 w-3 h-3 transition-all duration-200
        ${checked ? 'left-5 bg-gold' : 'left-1 bg-faint'}`}
    />
  </button>
);

function describeIndex(rag: RagStatus): string {
  switch (rag.state) {
    case 'missing': return 'Not built yet.';
    case 'fresh': return `Up to date (${rag.chunks} chunks).`;
    case 'stale': return `Out of date: ${rag.new.length} new, ${rag.changed.length} changed, ${rag.removed.length} removed. `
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
          checked={rag.auto_update}
          onChange={onAutoUpdate}
          label="Toggle automatic index update"
        />
      </div>
    </div>
  );
}

export default function DebugSettingsManager({ isLoading: parentLoading }: DebugSettingsManagerProps) {
  const { capabilities } = useCapabilities();
  const [settings, setSettings] = useState<DebugSettings | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [isSaving, setIsSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [successMessage, setSuccessMessage] = useState<string | null>(null);

  const [clearingConnections, setClearingConnections] = useState(false);
  const [environmentFallbacks, setEnvironmentFallbacks] = useState<ConnectionProvider[] | null>(null);
  const [showPurgeConfirmation, setShowPurgeConfirmation] = useState(false);
  const [purgeInProgress, setPurgeInProgress] = useState(false);
  const [purgeResult, setPurgeResult] = useState<PurgeDataResponse | null>(null);

  const rebuilding = capabilities?.rag.state === 'rebuilding';
  useEffect(() => {
    if (!rebuilding) return;
    const timer = window.setInterval(() => window.dispatchEvent(new Event(CAPABILITIES_CHANGED)), 3000);
    return () => window.clearInterval(timer);
  }, [rebuilding]);

  useEffect(() => {
    const fetchSettings = async () => {
      setIsLoading(true);
      setError(null);
      try {
        const response = await getDebugSettings();
        if (response.error) {
          setError(response.error.message);
        } else if (response.data) {
          setSettings(response.data);
        }
      } catch (err) {
        setError('Failed to load debug settings. Please try again.');
        console.error('Debug settings fetch error:', err);
      } finally {
        setIsLoading(false);
      }
    };
    fetchSettings();
  }, []);

  const handleToggle = async (field: keyof DebugSettings) => {
    if (!settings) return;
    setIsSaving(true); setError(null); setSuccessMessage(null);
    const update: DebugSettingsUpdate = { [field]: !settings[field] };
    try {
      const response = await updateDebugSettings(update);
      if (response.error) {
        setError(response.error.message);
      } else if (response.data) {
        setSettings(response.data);
        setSuccessMessage('Settings updated');
        setTimeout(() => setSuccessMessage(null), 3000);
      }
    } catch {
      setError('Failed to update settings. Please try again.');
    } finally {
      setIsSaving(false);
    }
  };

  const handleModeChange = async (mode: ContextMode) => {
    if (!settings) return;
    setIsSaving(true); setError(null); setSuccessMessage(null);
    const update: DebugSettingsUpdate = { context_retrieval_mode: mode };
    try {
      const response = await updateDebugSettings(update);
      if (response.error) {
        setError(response.error.message);
      } else if (response.data) {
        setSettings(response.data);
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

  const handleClearConnections = async () => {
    if (!window.confirm('Clear saved connections for all providers?')) return;
    setClearingConnections(true);
    setError(null);
    setEnvironmentFallbacks(null);
    const response = await clearSavedConnections();
    if (response.data) {
      setEnvironmentFallbacks(response.data.environment_fallbacks);
    } else {
      setError(response.error?.message ?? 'Failed to clear saved connections.');
    }
    setClearingConnections(false);
  };

  const handlePurgeData = async () => {
    setPurgeInProgress(true); setError(null); setPurgeResult(null);
    try {
      const response = await purgeAllData(true);
      if (response.error) {
        setError(response.error.message);
      } else if (response.data) {
        setPurgeResult(response.data);
        setSuccessMessage('Creative work reset');
        setTimeout(() => {
          setSuccessMessage(null);
          setPurgeResult(null);
          setShowPurgeConfirmation(false);
        }, 10000);
      }
    } catch {
      setError('Failed to reset creative work. Please try again.');
    } finally {
      setPurgeInProgress(false);
    }
  };

  if (isLoading || parentLoading) {
    return (
      <div className="flex items-center justify-center py-12">
        <div className="animate-spin h-8 w-8 border border-gold rounded-full border-t-transparent" />
      </div>
    );
  }

  if (!settings) {
    return (
      <div className="py-8 text-center">
        <p className="font-caption text-sm text-dim">Failed to load debug settings</p>
      </div>
    );
  }

  return (
    <div className="space-y-8">
      {/* Feedback messages */}
      {successMessage && (
        <div className="border-l-2 border-success pl-4 py-1">
          <p className="font-caption text-sm text-success">{successMessage}</p>
        </div>
      )}
      {error && (
        <div className="border-l-2 border-rubric pl-4 py-1">
          <p className="font-caption text-sm text-rubric">{error}</p>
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
            {settings.vector_store_enabled
              ? 'Restart the app to enable Smart Search.'
              : 'Enable Vector RAG Mode below to use Smart Search.'}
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

      <div className="double-rule" />

      {/* Toggle rows */}
      <div className="space-y-5">
        <p className="rubric-label">Debug Toggles</p>

        {/* Vector RAG Mode */}
        <div className="flex items-start justify-between gap-4">
          <div className="min-w-0">
            <div className="font-body text-sm text-ink">Vector RAG Mode</div>
            <div className="font-caption text-xs text-dim mt-0.5">
              Enable vector-based RAG for historical context retrieval.
              <span className="block mt-1 text-warning">Requires server restart to take effect.</span>
            </div>
          </div>
          <ManuscriptToggle
            checked={settings.vector_store_enabled}
            onChange={() => handleToggle('vector_store_enabled')}
            disabled={isSaving}
            label="Toggle Vector RAG mode"
          />
        </div>

        {/* RAG Debug Mode */}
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

        {/* Agent Prompt Logging */}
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
      </div>

      <div className="double-rule" />

      {/* Info note */}
      <div className="border-l-2 border-quantum pl-4 py-1">
        <p className="font-caption text-xs text-dim">
          Debug settings are stored as environment variables. Some changes (like RAG mode toggle) may
          require a backend restart. Debug logs appear in the backend terminal, not the frontend.
        </p>
      </div>

      <div className="double-rule" />

      <div className="border border-border p-5 space-y-3">
        <p className="font-caption text-sm text-dim">Clear the API keys and provider URLs saved in Settings.</p>
        <button
          type="button"
          onClick={handleClearConnections}
          disabled={clearingConnections || purgeInProgress}
          className="px-5 py-2.5 border border-border text-dim hover:border-gold-dim hover:text-ink
                     font-mono text-xs tracking-widest uppercase transition-colors disabled:opacity-40"
        >
          {clearingConnections ? 'Clearing…' : 'Clear saved connections'}
        </button>
        {environmentFallbacks && (
          <p role="status" className="font-caption text-sm text-success">
            Saved connections cleared. {environmentFallbacks.length > 0
              ? `Still using environment values for ${environmentFallbacks.join(', ')}.`
              : 'No environment fallbacks are active.'}
          </p>
        )}
      </div>

      {/* Danger Zone */}
      <div className="border border-rubric-dim bg-rubric/5 p-5 space-y-3">
        <div className="flex items-center gap-2">
          <span className="font-mono text-xs text-rubric tracking-widest uppercase">§ Danger Zone</span>
          <span className="text-rubric-dim">—</span>
          <span className="font-caption text-sm text-rubric">Reset creative work</span>
        </div>
        <p className="font-caption text-sm text-dim">
          Permanently delete all timelines, skeleton drafts, generations, audio, images, and vector data.
          This action <strong className="text-ink">cannot be undone</strong>.
          Configuration and ground truth data will be preserved.
        </p>

        {!showPurgeConfirmation ? (
          <button
            onClick={() => setShowPurgeConfirmation(true)}
            disabled={isSaving || purgeInProgress || clearingConnections}
            className="bg-rubric/10 hover:bg-rubric/20 border border-rubric-dim text-rubric
                       font-mono text-xs tracking-widest uppercase px-5 py-2.5
                       transition-colors disabled:opacity-40 disabled:cursor-not-allowed"
          >
            Reset creative work
          </button>
        ) : (
          <div className="space-y-4">
            <div className="border border-warning/40 bg-warning/5 p-4">
              <p className="font-caption text-sm text-warning font-semibold mb-2">Are you absolutely sure?</p>
              <p className="font-caption text-xs text-dim mb-2">This will permanently delete:</p>
              <ul className="font-caption text-xs text-dim space-y-1 mb-3">
                <li>• All timelines and generations</li>
                <li>• All skeleton drafts (workflow drafts)</li>
                <li>• All audio scripts and files</li>
                <li>• All images and media</li>
                <li>• Vector store data (generated content only)</li>
              </ul>
              <p className="font-caption text-xs text-success">
                ✓ Configuration settings and ground truth historical data will be preserved.
              </p>
            </div>

            {purgeResult && (
              <div className="border-l-2 border-success pl-4 py-1 space-y-1">
                <div className="font-caption text-sm text-success font-semibold">Creative work reset</div>
                <div className="font-mono text-xs text-dim space-y-0.5">
                  <div>timelines deleted: {purgeResult.stats.timelines_deleted}</div>
                  <div>skeleton drafts deleted: {purgeResult.stats.skeletons_deleted}</div>
                  <div>image prompts deleted: {purgeResult.stats.image_prompts_deleted}</div>
                  <div>script translations deleted: {purgeResult.stats.script_translations_deleted}</div>
                  <div>audio files deleted: {purgeResult.stats.filesystem_audio_deleted}</div>
                  <div>images deleted: {purgeResult.stats.filesystem_images_deleted}</div>
                  <div>vector store purged: {purgeResult.stats.vector_store_purged ? 'yes' : 'no'}</div>
                  {purgeResult.stats.errors.length > 0 && (
                    <div className="mt-2 pt-2 border-t border-warning/30 text-warning space-y-0.5">
                      {purgeResult.stats.errors.map((e, i) => <div key={i}>— {e}</div>)}
                    </div>
                  )}
                </div>
              </div>
            )}

            <div className="flex gap-3">
              <button
                onClick={handlePurgeData}
                disabled={purgeInProgress || clearingConnections}
                className="bg-rubric/10 hover:bg-rubric/20 border border-rubric text-rubric
                           font-mono text-xs tracking-widest uppercase px-5 py-2.5
                           transition-colors disabled:opacity-40 disabled:cursor-not-allowed
                           flex items-center gap-2"
              >
                {purgeInProgress ? (
                  <>
                    <div className="animate-spin rounded-full h-3 w-3 border border-rubric border-t-transparent" />
                    PURGING...
                  </>
                ) : 'YES, RESET CREATIVE WORK'}
              </button>
              <button
                onClick={() => setShowPurgeConfirmation(false)}
                disabled={purgeInProgress}
                className="px-5 py-2.5 border border-border text-dim hover:border-gold-dim hover:text-ink
                           font-mono text-xs tracking-widest uppercase transition-colors
                           disabled:opacity-40 disabled:cursor-not-allowed"
              >
                CANCEL
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
