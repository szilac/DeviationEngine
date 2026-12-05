import { useCallback } from 'react';
import { addGenerationsToRippleMap, generateRippleMap, getRippleMap } from '../services/api';
import type { RippleMap } from '../types';
import { useConnection } from './useConnection';
import { useOperationJob } from './useOperationJob';

export function useRippleMapJob(
  timelineId: string | undefined,
  onResult: (map: RippleMap) => void,
  setError: (message: string | null) => void,
) {
  const { requireConnection } = useConnection();
  const reloadMap = useCallback(async () => {
    if (!timelineId) return;
    const result = await getRippleMap(timelineId);
    if (result.data) onResult(result.data);
    else setError(result.error?.message ?? 'Could not load the generated ripple map.');
  }, [timelineId, onResult, setError]);

  const operation = useOperationJob(`ripple:${timelineId}`, reloadMap);

  async function submitRippleMap(generationIds: string[], extend: boolean) {
    if (!timelineId || !generationIds.length || !(await requireConnection())) return;
    setError(null);
    const kind = extend ? 'extend-ripple-map' : 'generate-ripple-map';
    const send = extend ? addGenerationsToRippleMap : generateRippleMap;
    await operation.submit(kind, { generationIds }, key => send(timelineId, generationIds, key));
  }

  return { ...operation, submitRippleMap };
}
