/**
 * Settings Page Component.
 *
 * One page: connections and the global model (§ I), context and index (§ II), and a collapsed
 * Advanced block (§ III–VI): per-agent models, translation usage, diagnostics, data management.
 */

import { useState, useEffect } from 'react';
import type { ReactNode } from 'react';
import { useLocation } from 'react-router-dom';
import LLMConfigForm from '../components/LLMConfigForm';
import ProviderCards from '../components/ProviderCards';
import ContextIndexSettings from '../components/ContextIndexSettings';
import AgentLLMConfigManager from '../components/AgentLLMConfigManager';
import TranslationConfigManager from '../components/TranslationConfigManager';
import DiagnosticsSettings from '../components/DiagnosticsSettings';
import DataManagement from '../components/DataManagement';
import {
  getLLMConfig,
  updateLLMConfig,
  getEnabledModels,
  getAllLLMConfigs,
  setAgentLLMConfig,
  deleteAgentLLMConfig,
} from '../services/api';
import type {
  LLMConfig,
  LLMConfigRequest,
  EnabledModels,
  AllLLMConfigs,
  AgentType,
  AgentLLMConfigRequest,
} from '../types';

const ADVANCED_ANCHORS = ['#advanced', '#agents', '#translation', '#diagnostics', '#data'];

const ChevronIcon = ({ open }: { open: boolean }) => (
  <svg
    aria-hidden="true"
    focusable="false"
    width="12" height="8" viewBox="0 0 12 8" fill="none"
    className={`transition-transform duration-300 ${open ? 'rotate-180' : ''}`}
  >
    <path d="M1 1l5 5 5-5" stroke="currentColor" strokeWidth="1.2"/>
  </svg>
);

function Section({ id, roman, label, desc, children }: {
  id: string; roman: string; label: string; desc: string; children: ReactNode;
}) {
  return (
    <section id={id} className="border border-gold/40 bg-surface scroll-mt-24">
      <div className="px-6 py-5 bg-gold/10">
        <h2 className="rubric-label mb-1.5">§ {roman}.&nbsp;&nbsp;{label.toUpperCase()}</h2>
        <p className="font-caption text-sm text-dim">{desc}</p>
      </div>
      <div className="border-t border-border px-6 py-6">{children}</div>
    </section>
  );
}

export default function SettingsPage() {
  const [currentConfig, setCurrentConfig] = useState<LLMConfig | null>(null);
  const [allLLMConfigs, setAllLLMConfigs] = useState<AllLLMConfigs | null>(null);
  const [enabledModels, setEnabledModels] = useState<EnabledModels | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [isSaving, setIsSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [agentError, setAgentError] = useState<string | null>(null);

  const { hash } = useLocation();
  const [advancedOpen, setAdvancedOpen] = useState(() => ADVANCED_ANCHORS.includes(hash));

  useEffect(() => {
    const fetchData = async () => {
      setIsLoading(true);
      setError(null);
      try {
        const [configResponse, modelsResponse, allConfigsResponse] = await Promise.all([
          getLLMConfig(),
          getEnabledModels(),
          getAllLLMConfigs(),
        ]);
        if (configResponse.error) {
          setError(configResponse.error.message);
        } else if (configResponse.data) {
          setCurrentConfig(configResponse.data);
        }
        if (modelsResponse.error) {
          setError(modelsResponse.error.message);
        } else if (modelsResponse.data) {
          setEnabledModels(modelsResponse.data);
        }
        if (allConfigsResponse.error) {
          setAgentError(allConfigsResponse.error.message);
        } else if (allConfigsResponse.data) {
          setAllLLMConfigs(allConfigsResponse.data);
        }
      } catch {
        setError('Failed to load settings. Please try again.');
      } finally {
        setIsLoading(false);
      }
    };
    fetchData();
  }, []);

  // A link to #advanced (or one of its parts) opens the block and scrolls to the anchor.
  useEffect(() => {
    if (ADVANCED_ANCHORS.includes(hash)) setAdvancedOpen(true);
  }, [hash]);

  useEffect(() => {
    if (isLoading || !hash) return;
    document.getElementById(hash.slice(1))?.scrollIntoView();
  }, [isLoading, hash, advancedOpen]);

  const handleSave = async (config: LLMConfigRequest) => {
    setIsSaving(true);
    setError(null);
    try {
      const response = await updateLLMConfig(config);
      if (response.error) {
        setError(response.error.message);
      } else if (response.data) {
        setCurrentConfig(response.data);
        return true;
      }
    } catch {
      setError('Failed to save configuration. Please try again.');
    } finally {
      setIsSaving(false);
    }
    return false;
  };

  const handleSaveAgentConfig = async (agentType: AgentType, config: AgentLLMConfigRequest) => {
    setIsSaving(true);
    setAgentError(null);
    try {
      const response = await setAgentLLMConfig(agentType, config);
      if (response.error) {
        setAgentError(response.error.message);
        return false;
      }
      const allConfigsResponse = await getAllLLMConfigs();
      if (allConfigsResponse.data) setAllLLMConfigs(allConfigsResponse.data);
      return true;
    } catch {
      setAgentError('Failed to save agent configuration. Please try again.');
      return false;
    } finally {
      setIsSaving(false);
    }
  };

  const handleDeleteAgentConfig = async (agentType: AgentType) => {
    setIsSaving(true);
    setAgentError(null);
    try {
      const response = await deleteAgentLLMConfig(agentType);
      if (response.error) {
        setAgentError(response.error.message);
      } else {
        const allConfigsResponse = await getAllLLMConfigs();
        if (allConfigsResponse.data) setAllLLMConfigs(allConfigsResponse.data);
      }
    } catch {
      setAgentError('Failed to delete agent configuration. Please try again.');
    } finally {
      setIsSaving(false);
    }
  };

  return (
    <div className="min-h-screen py-12 px-4">
      <div className="max-w-[720px] mx-auto">

        {/* Page header */}
        <div className="mb-10">
          <h1 className="font-display text-4xl text-gold mb-1">Configuration</h1>
          <p className="font-caption text-base text-dim italic">
            Deviation Engine operational parameters
          </p>
          <div className="double-rule mt-4" />
        </div>

        {/* Global loading spinner */}
        {isLoading && (
          <div className="flex items-center justify-center py-16" role="status" aria-label="Loading settings…">
            <div aria-hidden="true" className="animate-spin h-8 w-8 border border-gold rounded-full border-t-transparent" />
          </div>
        )}

        {!isLoading && (
          <div className="space-y-4">
            <Section id="connections" roman="I" label="Connections & Model"
              desc="Connect providers, then choose the global model from the models you enable">
              <div className="space-y-8">
                <ProviderCards />
                <LLMConfigForm
                  currentConfig={currentConfig}
                  enabledModels={enabledModels}
                  onModelsChange={(provider, models) => setEnabledModels((previous) => ({
                    google: [], openai: [], anthropic: [], openrouter: [], cliproxy: [],
                    ...previous,
                    [provider]: models,
                  }))}
                  onSave={handleSave}
                  isLoading={isSaving}
                  error={error}
                />
              </div>
            </Section>

            <Section id="context" roman="II" label="Context & Index"
              desc="The default context mode and the Smart Search index">
              <ContextIndexSettings />
            </Section>

            {/* Advanced, collapsed by default */}
            <section id="advanced" className="border border-border bg-surface scroll-mt-24">
              <button
                type="button"
                onClick={() => setAdvancedOpen((open) => !open)}
                className="w-full px-6 py-4 flex items-center justify-between text-left hover:bg-overlay transition-colors"
                aria-expanded={advancedOpen}
                aria-controls="settings-advanced-panel"
              >
                <span>
                  <span className="rubric-label block mb-1">Advanced</span>
                  <span className="font-caption text-sm text-dim">
                    Per-agent models, translation usage, diagnostics, and data management
                  </span>
                </span>
                <span className="text-dim"><ChevronIcon open={advancedOpen} /></span>
              </button>

              {advancedOpen && (
                <div id="settings-advanced-panel" className="border-t border-border p-4 space-y-4">
                  <Section id="agents" roman="III" label="Per-Agent Models"
                    desc="Override the global model, token limit and temperature per AI agent">
                    <AgentLLMConfigManager
                      allConfigs={allLLMConfigs}
                      enabledModels={enabledModels}
                      onSaveAgentConfig={handleSaveAgentConfig}
                      onDeleteAgentConfig={handleDeleteAgentConfig}
                      isLoading={isSaving}
                      error={agentError}
                    />
                  </Section>

                  <Section id="translation" roman="IV" label="Translation Usage"
                    desc="DeepL usage and tier (the DeepL key is set in § I)">
                    <TranslationConfigManager isLoading={isSaving} />
                  </Section>

                  <Section id="diagnostics" roman="V" label="Diagnostics"
                    desc="Debug logging for retrieval and agent prompts">
                    <DiagnosticsSettings />
                  </Section>

                  <Section id="data" roman="VI" label="Data Management"
                    desc="Saved connections, creative work and backups">
                    <DataManagement />
                  </Section>
                </div>
              )}
            </section>
          </div>
        )}
      </div>
    </div>
  );
}
