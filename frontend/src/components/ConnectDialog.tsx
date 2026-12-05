import { useId, useState } from 'react';
import type { FormEvent } from 'react';
import {
  refreshModels, replaceEnabledModels, testConnection,
  updateConnection, updateLLMConfig, updateTranslationConfig,
} from '../services/api';
import type {
  ConnectionProvider, ConnectionStatus, LLMProvider, ProviderModelRefresh,
} from '../types';
import Dialog from './ui/Dialog';

const providerNames: Record<ConnectionProvider, string> = {
  google: 'Google Gemini',
  openrouter: 'OpenRouter',
  anthropic: 'Anthropic',
  openai: 'OpenAI',
  cliproxy: 'CLIProxy',
  deepl: 'DeepL',
};

const stateLabels = {
  none: 'No connection saved',
  saved: 'Saved, not connected',
  connected: 'Connected',
  failed: 'Saved, not connected',
};

const field = 'w-full border border-border bg-vellum px-3 py-2 font-mono text-sm text-ink focus:border-gold';
const button = 'border border-gold px-3 py-2 font-mono text-xs text-gold hover:bg-gold/10 disabled:opacity-40';

interface ConnectDialogProps {
  initialProvider: ConnectionProvider;
  status: ConnectionStatus | null;
  statusError: string | null;
  onStatusChange: () => Promise<ConnectionStatus | undefined>;
  onClose: () => void;
}

export default function ConnectDialog({
  initialProvider, status, statusError, onStatusChange, onClose,
}: ConnectDialogProps) {
  const [provider, setProvider] = useState(initialProvider);
  const [key, setKey] = useState('');
  const [baseUrl, setBaseUrl] = useState('');
  const [catalog, setCatalog] = useState<ProviderModelRefresh | null>(null);
  const [model, setModel] = useState('');
  const [quota, setQuota] = useState<number>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const fieldId = useId();
  const connection = status?.providers[provider];
  const options = catalog ? [...new Set([
    ...catalog.model_ids, ...catalog.enabled_models.map((entry) => entry.model_id),
  ])] : [];
  const hasNewConnection = Boolean(key.trim() || baseUrl.trim());

  const chooseProvider = (value: ConnectionProvider) => {
    setProvider(value);
    setKey('');
    setBaseUrl('');
    setCatalog(null);
    setModel('');
    setQuota(undefined);
    setError(null);
  };

  const loadModels = async (target: LLMProvider) => {
    const refreshed = await refreshModels(target);
    const listing = refreshed.data?.[target];
    if (!listing || listing.error) {
      setError(listing?.error ?? refreshed.error?.message ?? 'Could not refresh models.');
      return;
    }
    const selected = listing.preferred_default
      ?? listing.enabled_models.find((entry) => entry.is_default)?.model_id
      ?? listing.model_ids[0]
      ?? listing.enabled_models[0]?.model_id
      ?? '';
    setCatalog(listing);
    setModel(selected);
    if (!selected) setError('This provider returned no models.');
  };

  const handleTest = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setCatalog(null);
    setQuota(undefined);
    setError(null);
    try {
      if (hasNewConnection) {
        const saved = await updateConnection(provider, {
          api_key: key.trim() || undefined,
          base_url: baseUrl.trim() || undefined,
        });
        if (!saved.data) {
          setError(saved.error?.message ?? 'Could not save the connection.');
          return;
        }
        setKey('');
        setBaseUrl('');
      }

      const test = await testConnection(provider);
      await onStatusChange();
      if (!test.data?.ok) {
        setError(test.data?.error ?? test.error?.message ?? 'Could not test the connection.');
        return;
      }

      if (provider === 'deepl') {
        setQuota(test.data.quota ?? undefined);
        const config = await updateTranslationConfig({ api_tier: 'auto', enabled: true });
        if (!config.data) setError(config.error?.message ?? 'Could not enable DeepL translation.');
      } else {
        await loadModels(provider);
      }
    } finally {
      setBusy(false);
    }
  };

  const handleSetGlobal = async () => {
    if (provider === 'deepl' || !model || !catalog) return;
    setBusy(true);
    setError(null);
    try {
      const source = catalog.enabled_models.find((entry) => entry.model_id === model)?.source ?? 'fetched';
      const enabled = await replaceEnabledModels(provider, {
        models: [{ model_id: model, source }],
        default_model_id: model,
        preserve_existing: true,
      });
      if (!enabled.data) {
        setError(enabled.error?.message ?? 'Could not enable the model.');
        return;
      }
      const config = await updateLLMConfig({ provider, model_name: model });
      if (!config.data) {
        setError(config.error?.message ?? 'Could not set the global model.');
        return;
      }
      const updated = await onStatusChange();
      if (updated?.ready && updated.global.provider === provider && updated.global.model === model) onClose();
      else setError('Could not confirm readiness. Test the connection again.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog
      open
      onOpenChange={(open) => { if (!open && !busy) onClose(); }}
      title="Connect a provider"
      description="Checking the connection is free. Generations are billed by your provider."
      aboveDialogs
    >
      <div className="space-y-4">
        <div className="space-y-1">
          <label htmlFor={`${fieldId}-provider`} className="block font-caption text-sm text-dim">Provider</label>
          <select id={`${fieldId}-provider`} className={field} value={provider} disabled={busy}
            onChange={(event) => chooseProvider(event.target.value as ConnectionProvider)}>
            {Object.entries(providerNames).map(([id, name]) => <option key={id} value={id}>{name}</option>)}
          </select>
        </div>
        {connection && (
          <p role="status" className="font-mono text-xs text-dim">
            {stateLabels[connection.state]}
            {connection.source === 'env' && ' (environment)'}
            {connection.checked_at && (
              <> · <time dateTime={connection.checked_at}>{new Date(connection.checked_at).toLocaleString()}</time></>
            )}
            {quota !== undefined && <> · {quota.toLocaleString()} characters remaining</>}
          </p>
        )}
        <form className="space-y-3" onSubmit={handleTest}>
          {provider === 'cliproxy' && (
            <label className="block space-y-1">
              <span className="font-caption text-sm text-dim">CLIProxy URL</span>
              <input className={field} type="url" value={baseUrl} placeholder="http://localhost:8317/v1"
                disabled={busy} onChange={(event) => setBaseUrl(event.target.value)} />
            </label>
          )}
          <label className="block space-y-1">
            <span className="font-caption text-sm text-dim">{provider === 'cliproxy' ? 'API key (optional)' : 'API key'}</span>
            <input className={field} type="password" autoComplete="off" value={key}
              disabled={busy} onChange={(event) => setKey(event.target.value)} />
          </label>
          <button type="submit" className={button} disabled={
            busy || (!hasNewConnection && (!connection || connection.source === 'none'))
          }>
            {hasNewConnection ? 'Save and test' : 'Test connection'}
          </button>
        </form>
        {options.length > 0 && (
          <div className="space-y-3 border-t border-border pt-3">
            <div className="space-y-1">
              <label htmlFor={`${fieldId}-model`} className="block font-caption text-sm text-dim">Global model</label>
              <select id={`${fieldId}-model`} className={field} value={model} disabled={busy}
                onChange={(event) => setModel(event.target.value)}>
                {options.map((id) => <option key={id} value={id}>{id}</option>)}
              </select>
            </div>
            <button type="button" className={button} disabled={busy || hasNewConnection || !model}
              onClick={handleSetGlobal}>
              Set as global model
            </button>
          </div>
        )}
        {busy && <p role="status" className="font-mono text-xs text-dim">Working…</p>}
        {(error || connection?.error || statusError) && (
          <p role="alert" className="font-mono text-xs text-rubric">{error || connection?.error || statusError}</p>
        )}
      </div>
    </Dialog>
  );
}
