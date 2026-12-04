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

/** Why Smart Search cannot run now, with where to fix it; null when it can. */
export function smartSearchBlock(
  capabilities: Capabilities | null,
): { reason: string; setup: { provider: 'google' } | { to: string } } | null {
  if (!capabilities) return null;
  const { rag, embeddings } = capabilities;
  if (rag.usable && embeddings.available) return null;
  const index = { to: '/settings/advanced#debug' };
  if (rag.state === 'disabled') return { reason: 'The vector store is disabled.', setup: index };
  if (!embeddings.available) {
    return { reason: embeddings.reason ?? 'Embeddings are not available.', setup: { provider: 'google' } };
  }
  const reasons: Record<string, string> = {
    missing: 'The ground truth index is missing.',
    incompatible: 'The ground truth index needs a rebuild.',
    rebuilding: 'The ground truth index is being rebuilt.',
  };
  return { reason: reasons[rag.state] ?? 'The ground truth index is unavailable.', setup: index };
}
