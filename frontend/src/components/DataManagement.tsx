/**
 * Data Management (Settings § VI): clear saved connections, reset creative work, and where backups live.
 */

import { useState } from 'react';
import { purgeAllData, clearSavedConnections } from '../services/api';
import type { PurgeDataResponse, ConnectionsCleared } from '../types';

export default function DataManagement() {
  const [error, setError] = useState<string | null>(null);
  const [successMessage, setSuccessMessage] = useState<string | null>(null);
  const [clearingConnections, setClearingConnections] = useState(false);
  const [environmentFallbacks, setEnvironmentFallbacks] = useState<ConnectionsCleared['environment_fallbacks'] | null>(null);
  const [showPurgeConfirmation, setShowPurgeConfirmation] = useState(false);
  const [purgeInProgress, setPurgeInProgress] = useState(false);
  const [purgeResult, setPurgeResult] = useState<PurgeDataResponse | null>(null);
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
            disabled={purgeInProgress || clearingConnections}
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

      <div className="border border-border p-5 space-y-2">
        <p className="rubric-label">Backups</p>
        <p className="font-caption text-sm text-dim">
          Your data lives in the data folder next to the app. To copy it somewhere safe, run{' '}
          <code className="font-mono text-gold">python start.py backup</code> in a terminal.
        </p>
      </div>
    </div>
  );
}
