import { useRef } from 'react';
import type { GenerationJobKind } from '../types';

export function useGenerationKey() {
  const keys = useRef(new Map<string, string>());

  const keyFor = (kind: GenerationJobKind, request: object): string => {
    const submission = JSON.stringify([kind, request]);
    const existing = keys.current.get(submission);
    if (existing) return existing;

    const bytes = crypto.getRandomValues(new Uint8Array(16));
    const key = Array.from(bytes, byte => byte.toString(16).padStart(2, '0')).join('');
    keys.current.set(submission, key);
    return key;
  };
  return Object.assign(keyFor, {
    clear(kind: GenerationJobKind, request: object) {
      keys.current.delete(JSON.stringify([kind, request]));
    },
  });
}
