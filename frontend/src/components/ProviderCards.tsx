/**
 * Provider cards (Settings § I): connection state, source, and Connect / Test / Clear for every provider.
 * Connecting reuses the shared Connect dialog; state comes from the capabilities in the connection context.
 */

import { useState } from 'react';
import { clearSavedConnections, testConnection } from '../services/api';
import { useCapabilities } from '../hooks/useCapabilities';
import { useConnection } from '../hooks/useConnection';
import type { ConnectionProvider } from '../types';
import ConnectionSourceBadge from './ConnectionSourceBadge';

const PROVIDERS: { id: ConnectionProvider; name: string; hint: string }[] = [
  { id: 'google', name: 'Google Gemini', hint: 'Language model, embeddings for Smart Search, speech and images' },
  { id: 'openai', name: 'OpenAI', hint: 'Language model' },
  { id: 'anthropic', name: 'Anthropic', hint: 'Language model' },
  { id: 'openrouter', name: 'OpenRouter', hint: 'Many providers through one key' },
  { id: 'cliproxy', name: 'CLIProxy', hint: 'Your Claude, OpenAI or Antigravity subscription as an API' },
  { id: 'deepl', name: 'DeepL', hint: 'Translation of generated content' },
];

const stateLabels = {
  none: 'No connection saved',
  saved: 'Saved, not tested',
  connected: 'Connected',
  failed: 'Saved, not connected',
};

const actionButton = 'border border-border px-3 py-1.5 font-mono text-xs tracking-widest uppercase text-dim '
  + 'hover:border-gold-dim hover:text-ink transition-colors disabled:opacity-40 disabled:cursor-not-allowed';

function CLIProxyHelp() {
  return (
    <details className="mt-3 border-t border-border pt-3">
      <summary className="cursor-pointer font-caption text-xs text-gold">How to set up CLIProxy</summary>
      <div className="mt-3 space-y-3">
        <p className="font-caption text-xs text-dim">
          Use <strong className="text-ink">Antigravity</strong> (free — Gemini 3 Pro),
          your <strong className="text-ink">Claude Pro/Max</strong> subscription,
          or your <strong className="text-ink">OpenAI</strong> subscription as an API — no extra token costs.
          CLIProxyAPI runs locally and exposes an OpenAI-compatible endpoint at{' '}
          <code className="font-mono text-gold">http://localhost:8317/v1</code>.
        </p>
        <ol className="space-y-1 font-caption text-xs text-dim list-decimal list-inside">
          <li>
            Run the installer in a terminal:{' '}
            <code className="font-mono text-gold break-all">
              curl -fsSL https://raw.githubusercontent.com/brokechubb/cliproxyapi-installer/refs/heads/master/cliproxyapi-installer | bash
            </code>
          </li>
          <li>
            Open <code className="font-mono text-gold">config.yaml</code> and remove the example API keys on line 35.
          </li>
          <li>
            In the <code className="font-mono text-gold">cliproxyapi</code> folder, log in once with your provider:{' '}
            <code className="font-mono text-gold">./cli-proxy-api -antigravity-login</code>
            {' '}·{' '}
            <code className="font-mono text-gold">-claude-login</code>
            {' '}·{' '}
            <code className="font-mono text-gold">-codex-login</code>
          </li>
          <li>
            Start the proxy: <code className="font-mono text-gold">./cli-proxy-api</code>
            {' '}— keep it running alongside Deviation Engine.
          </li>
          <li>Press Connect on this card to save the URL, test it and choose a model.</li>
        </ol>
        <p className="font-caption text-xs text-faint">
          Docs &amp; help: help.router-for.me · github.com/router-for-me/CLIProxyAPI
        </p>
      </div>
    </details>
  );
}

export default function ProviderCards() {
  const { capabilities } = useCapabilities();
  const { openConnect } = useConnection();
  const [busy, setBusy] = useState<ConnectionProvider | null>(null);
  const [notes, setNotes] = useState<Partial<Record<ConnectionProvider, { ok: boolean; text: string }>>>({});

  const note = (provider: ConnectionProvider, ok: boolean, text: string) =>
    setNotes((previous) => ({ ...previous, [provider]: { ok, text } }));

  const handleTest = async (provider: ConnectionProvider) => {
    setBusy(provider);
    const response = await testConnection(provider);
    if (response.data?.ok) note(provider, true, 'Connection works.');
    else note(provider, false, response.data?.error ?? response.error?.message ?? 'Could not test the connection.');
    setBusy(null);
  };

  const handleClear = async (provider: ConnectionProvider) => {
    setBusy(provider);
    const response = await clearSavedConnections(provider);
    if (response.data) {
      note(provider, true, response.data.environment_fallbacks.includes(provider)
        ? 'Saved connection cleared. Still using the environment value.'
        : 'Saved connection cleared.');
    } else {
      note(provider, false, response.error?.message ?? 'Could not clear the connection.');
    }
    setBusy(null);
  };

  return (
    <div className="space-y-3">
      <p className="font-caption text-xs text-dim tracking-widest uppercase">Provider connections</p>
      {PROVIDERS.map(({ id, name, hint }) => {
        const status = capabilities?.generation.providers[id];
        const result = notes[id];
        return (
          <div key={id} className="border border-border bg-surface px-4 py-3" data-testid={`provider-card-${id}`}>
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <span className="font-body text-sm text-ink">{name}</span>
                  {status && <ConnectionSourceBadge source={status.source} />}
                </div>
                <p className="font-caption text-xs text-faint mt-0.5">{hint}</p>
                {status && (
                  <p role="status" className="font-mono text-xs text-dim mt-1">
                    {stateLabels[status.state]}
                    {status.checked_at && (
                      <> · <time dateTime={status.checked_at}>{new Date(status.checked_at).toLocaleString()}</time></>
                    )}
                  </p>
                )}
                {status?.error && <p className="font-mono text-xs text-rubric mt-1">{status.error}</p>}
              </div>
              <div className="flex gap-2">
                <button type="button" className={actionButton} disabled={busy === id} onClick={() => openConnect(id)}>
                  Connect
                </button>
                <button type="button" className={actionButton}
                  disabled={busy === id || !status || status.source === 'none'} onClick={() => handleTest(id)}>
                  {busy === id ? 'Working…' : 'Test'}
                </button>
                <button type="button" className={actionButton}
                  disabled={busy === id || status?.source !== 'saved'} onClick={() => handleClear(id)}>
                  Clear
                </button>
              </div>
            </div>
            {result && (
              <p role={result.ok ? 'status' : 'alert'}
                className={`font-caption text-xs mt-2 ${result.ok ? 'text-success' : 'text-rubric'}`}>
                {result.text}
              </p>
            )}
            {id === 'cliproxy' && <CLIProxyHelp />}
          </div>
        );
      })}
    </div>
  );
}
