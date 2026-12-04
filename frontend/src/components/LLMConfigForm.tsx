/**
 * LLM Configuration Form Component.
 *
 * Form for configuring LLM provider, model selection, and API keys.
 */

import { useState, useEffect } from 'react';
import type { LLMProvider, LLMConfig, LLMConfigRequest, EnabledModels, EnabledModel, ProviderConnections } from '../types';
import { useCLIProxyEnabled } from '../hooks/useCLIProxyEnabled';
import { getConnections, updateConnection } from '../services/api';
import ConnectionSourceBadge from './ConnectionSourceBadge';
import ModelCatalogPicker from './ModelCatalogPicker';

interface LLMConfigFormProps {
  currentConfig: LLMConfig | null;
  enabledModels: EnabledModels | null;
  onModelsChange: (provider: LLMProvider, models: EnabledModel[]) => void;
  onSave: (config: LLMConfigRequest) => Promise<boolean>;
  isLoading: boolean;
  error: string | null;
}

const fieldLabel = "block font-caption text-xs text-dim tracking-widest uppercase mb-2";
const bottomInput = "w-full bg-transparent border-0 border-b border-border text-ink font-mono text-sm py-2 px-0 focus:outline-none focus:border-gold placeholder-faint transition-colors disabled:opacity-50";
const bottomSelect = "w-full appearance-none bg-transparent border-0 border-b border-border text-ink font-mono text-sm py-2 pl-0 pr-8 focus:outline-none focus:border-gold transition-colors cursor-pointer disabled:opacity-50";

export default function LLMConfigForm({
  currentConfig,
  enabledModels,
  onModelsChange,
  onSave,
  isLoading,
  error,
}: LLMConfigFormProps) {
  const [provider, setProvider] = useState<LLMProvider>(currentConfig?.provider ?? 'google');
  const [modelName, setModelName] = useState<string | undefined>();
  const [connections, setConnections] = useState<ProviderConnections | null>(null);
  const [connectionProvider, setConnectionProvider] = useState<LLMProvider>('google');
  const [apiKey, setApiKey] = useState('');
  const [baseUrl, setBaseUrl] = useState<string | undefined>();
  const [savingConnection, setSavingConnection] = useState(false);
  const [connectionError, setConnectionError] = useState<string | null>(null);
  const [connectionSaved, setConnectionSaved] = useState(false);
  const [saveSuccess, setSaveSuccess] = useState(false);
  const [clipProxyEnabled] = useCLIProxyEnabled();

  useEffect(() => {
    let active = true;
    void getConnections().then((response) => {
      if (!active) return;
      if (response.data) setConnections(response.data);
      if (response.error) setConnectionError(response.error.message);
    });
    return () => { active = false; };
  }, []);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaveSuccess(false);

    if (await onSave({ provider, model_name: selectedModel || undefined })) {
      setModelName(undefined);
      setSaveSuccess(true);
      setTimeout(() => setSaveSuccess(false), 3000);
    }
  };

  const handleReset = () => {
    setProvider(currentConfig?.provider ?? 'google');
    setModelName(undefined);
    setSaveSuccess(false);
  };

  const selectConnection = (nextProvider: LLMProvider) => {
    setConnectionProvider(nextProvider);
    setApiKey('');
    setBaseUrl(undefined);
    setConnectionSaved(false);
    setConnectionError(null);
  };

  const handleSaveConnection = async (e: React.FormEvent) => {
    e.preventDefault();
    setSavingConnection(true);
    setConnectionSaved(false);
    setConnectionError(null);
    const response = await updateConnection(connectionProvider, {
      api_key: apiKey.trim() || undefined,
      base_url: baseUrl,
    });
    if (response.data) {
      const updated = response.data;
      setConnections((previous) => previous && { ...previous, [connectionProvider]: updated });
      setApiKey('');
      setBaseUrl(undefined);
      setConnectionSaved(true);
    } else {
      setConnectionError(response.error?.message ?? 'Failed to save connection.');
    }
    setSavingConnection(false);
  };

  const providerNames: Record<LLMProvider, string> = {
    google: 'Google Gemini',
    openrouter: 'OpenRouter',
    anthropic: 'Anthropic Claude',
    openai: 'OpenAI',
    cliproxy: 'CLIProxy',
  };
  const connection = connections?.[connectionProvider];
  const usesBaseUrl = connectionProvider === 'cliproxy';

  const currentModels = enabledModels?.[provider] ?? [];
  const savedModel = currentConfig?.provider === provider ? currentConfig.model_name : null;
  const providerDefault = currentConfig?.provider && currentConfig.provider !== provider
    ? currentModels.find((model) => model.is_default)?.model_id
    : undefined;
  const candidate = modelName ?? savedModel ?? providerDefault;
  const selectedModel = currentModels.some((model) => model.model_id === candidate) ? candidate ?? '' : '';


  const providerHint: Record<LLMProvider, string> = {
    google: 'Direct Google Gemini API access',
    openrouter: 'OpenRouter provides access to multiple LLM providers',
    anthropic: 'Direct Anthropic Claude API access',
    openai: 'Direct OpenAI API access',
    cliproxy: 'Use your existing Claude Pro/Max or OpenAI subscription via CLIProxyAPI — no extra API token costs. Run CLIProxyAPI locally and point it at your subscription.',
  };

  return (
    <div className="space-y-6">
      <ModelCatalogPicker
        enabledModels={enabledModels}
        onModelsChange={onModelsChange}
        providerNames={providerNames}
      />
      <form onSubmit={handleSubmit} className="space-y-6">

        {/* Provider */}
        <div>
          <label htmlFor="provider" className={fieldLabel}>LLM Provider</label>
          <div className="relative">
            <select
              id="provider"
              value={provider}
              onChange={(e) => {
                setProvider(e.target.value as LLMProvider);
                setModelName(undefined);
              }}
              className={bottomSelect}
              disabled={isLoading}
            >
              <option value="google" style={{ backgroundColor: '#271E0A', color: '#E8D8A0' }}>Google Gemini</option>
              <option value="openrouter" style={{ backgroundColor: '#271E0A', color: '#E8D8A0' }}>OpenRouter</option>
              <option value="anthropic" style={{ backgroundColor: '#271E0A', color: '#E8D8A0' }}>Anthropic Claude</option>
              <option value="openai" style={{ backgroundColor: '#271E0A', color: '#E8D8A0' }}>OpenAI (ChatGPT)</option>
              {(clipProxyEnabled || Boolean(enabledModels?.cliproxy.length) || provider === 'cliproxy') && (
                <option value="cliproxy" style={{ backgroundColor: '#271E0A', color: '#E8D8A0' }}>CLIProxy (Subscription)</option>
              )}
            </select>
            <span className="absolute right-0 top-1/2 -translate-y-1/2 text-dim pointer-events-none">
              <svg width="12" height="7" viewBox="0 0 12 7" fill="none">
                <path d="M1 1l5 5 5-5" stroke="currentColor" strokeWidth="1.2"/>
              </svg>
            </span>
          </div>
          <p className="mt-1.5 font-caption text-xs text-faint">{providerHint[provider]}</p>
        </div>

        {/* Model */}
        <div>
          <label htmlFor="model" className={fieldLabel}>
            Model
            <span className="ml-2 text-faint normal-case font-mono">{currentModels.length} enabled</span>
          </label>
          <div className="relative">
            <select
              id="model"
              value={selectedModel}
              onChange={(e) => setModelName(e.target.value)}
              className={bottomSelect}
              disabled={isLoading || currentModels.length === 0}
            >
              <option value="" disabled>Choose an enabled model</option>
              {currentModels.map((model) => (
                <option key={model.model_id} value={model.model_id} style={{ backgroundColor: '#271E0A', color: '#E8D8A0' }}>
                  {model.model_id}{model.retired_at ? ' (retired)' : ''}
                </option>
              ))}
            </select>
            <span className="absolute right-0 top-1/2 -translate-y-1/2 text-dim pointer-events-none">
              <svg width="12" height="7" viewBox="0 0 12 7" fill="none">
                <path d="M1 1l5 5 5-5" stroke="currentColor" strokeWidth="1.2"/>
              </svg>
            </span>
          </div>
        </div>

        {/* Warning */}
        <div className="border-l-2 border-warning pl-4 py-1">
          <p className="font-caption text-sm text-warning/90">
            Changes apply to all new timeline generations
          </p>
        </div>

        {/* Error */}
        {error && (
          <div className="border-l-2 border-rubric pl-4 py-1">
            <p className="font-caption text-sm text-rubric">{error}</p>
          </div>
        )}

        {/* Success */}
        {saveSuccess && (
          <div className="border-l-2 border-success pl-4 py-1">
            <p className="font-caption text-sm text-success">Configuration saved successfully</p>
          </div>
        )}

        {/* Actions */}
        <div className="sticky bottom-0 bg-parchment border-t border-border pt-3 pb-3 -mx-6 px-6 flex gap-3 mt-4">
          <button
            type="submit"
            disabled={isLoading || !selectedModel}
            className="flex-1 bg-gold/10 hover:bg-gold/20 border border-gold text-gold
                       font-mono text-xs tracking-widest uppercase px-6 py-2.5
                       transition-colors disabled:opacity-40 disabled:cursor-not-allowed"
          >
            {isLoading ? 'SAVING…' : 'SAVE CONFIGURATION'}
          </button>
          <button
            type="button"
            onClick={handleReset}
            disabled={isLoading}
            className="px-6 py-2.5 border border-border text-dim hover:border-gold-dim hover:text-ink
                       font-mono text-xs tracking-widest uppercase transition-colors
                       disabled:opacity-40 disabled:cursor-not-allowed"
          >
            RESET
          </button>
        </div>
      </form>

      <form onSubmit={handleSaveConnection} className="border-t border-border pt-5 space-y-4">
        <p className={fieldLabel}>Provider connections</p>
        <div className="flex flex-wrap gap-2">
          {(Object.keys(providerNames) as LLMProvider[]).map((name) => {
            const source = connections?.[name].source;
            return (
              <button
                key={name}
                type="button"
                aria-pressed={name === connectionProvider}
                onClick={() => selectConnection(name)}
                disabled={savingConnection}
                className="flex items-center gap-2 border border-border px-2 py-1 font-caption text-sm text-dim aria-pressed:border-gold aria-pressed:text-ink"
              >
                {providerNames[name]}
                {source && <ConnectionSourceBadge source={source} />}
              </button>
            );
          })}
        </div>
        <div>
          <label htmlFor="connection-api-key" className={fieldLabel}>
            {providerNames[connectionProvider]} API Key
          </label>
          <input
            id="connection-api-key"
            type="password"
            value={apiKey}
            onChange={(e) => setApiKey(e.target.value)}
            placeholder="Enter a new API key"
            autoComplete="new-password"
            spellCheck={false}
            className={bottomInput}
            disabled={!connections || savingConnection}
          />
        </div>
        {usesBaseUrl && (
          <div>
            <label htmlFor="connection-base-url" className={fieldLabel}>
              {providerNames[connectionProvider]} Base URL
            </label>
            <input
              id="connection-base-url"
              type="text"
              value={baseUrl ?? connection?.base_url ?? ''}
              onChange={(e) => setBaseUrl(e.target.value)}
              placeholder="http://localhost:8317/v1"
              autoComplete="off"
              spellCheck={false}
              className={bottomInput}
              disabled={!connections || savingConnection}
            />
          </div>
        )}
        {connectionError && <p role="alert" className="font-caption text-sm text-rubric">{connectionError}</p>}
        {connectionSaved && <p role="status" className="font-caption text-sm text-success">Connection saved</p>}
        <button
          type="submit"
          disabled={!connections || savingConnection || (!apiKey.trim() && baseUrl === undefined)}
          className="bg-gold/10 hover:bg-gold/20 border border-gold text-gold
                     font-mono text-xs tracking-widest uppercase px-6 py-2.5
                     transition-colors disabled:opacity-40 disabled:cursor-not-allowed"
        >
          {savingConnection ? 'Saving…' : 'Save connection'}
        </button>
      </form>
    </div>
  );
}
