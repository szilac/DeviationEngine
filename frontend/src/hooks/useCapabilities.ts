import type { Capabilities, LLMProvider } from '../types';
import { useConnection } from './useConnection';

export function useCapabilities() {
  const { capabilities, capabilitiesError, recheckNotebookLM } = useConnection();
  return { capabilities, capabilitiesError, recheckNotebookLM };
}

export function isModelProviderConfigured(capabilities: Capabilities | null, provider: LLMProvider): boolean {
  const status = capabilities?.generation.providers[provider];
  return !!status && status.state !== 'none';
}

export function canSearchPreviousGenerations(capabilities: Capabilities | null): boolean {
  return capabilities?.context.configured === 'rag'
    && capabilities.rag.state !== 'disabled'
    && capabilities.embeddings.available;
}
