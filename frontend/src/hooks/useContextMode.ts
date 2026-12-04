import { useState } from 'react';
import type { ContextMode } from '../types';
import { smartSearchBlock, useCapabilities } from './useCapabilities';

/**
 * The context mode a form will send: the user's choice, else `initial` (a draft's stored mode),
 * else the configured default. `blocked` says why explicit Smart Search cannot run.
 */
export function useContextMode(initial?: ContextMode | null) {
  const { capabilities } = useCapabilities();
  const [chosen, setChosen] = useState<ContextMode | null>(null);
  const mode: ContextMode | undefined = chosen ?? initial ?? capabilities?.context.configured;
  const blocked = mode === 'rag' ? smartSearchBlock(capabilities) : null;
  return { mode, setMode: setChosen, blocked };
}
