import { useEffect, useState } from 'react';
import { useGenerationProgress } from './useGenerationProgress';
import { useGenerationKey } from './useGenerationKey';
import type { ApiResponse, GenerationJob, GenerationJobAccepted, GenerationJobKind } from '../types';

export function useOperationJob(scope: string, onSuccess: (job: GenerationJob) => void) {
  const storageKey = `generation-job:${scope}`;
  const [tracked, setTracked] = useState<{ scope: string; id: string } | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [submissionError, setSubmissionError] = useState<string | null>(null);
  const keyFor = useGenerationKey();

  useEffect(() => {
    const id = sessionStorage.getItem(storageKey);
    setTracked(id ? { scope, id } : null);
  }, [scope, storageKey]);

  const id = tracked?.scope === scope ? tracked.id : '';
  const progress = useGenerationProgress(id);
  const job = progress.job?.id === id ? progress.job : null;

  useEffect(() => {
    if (!job || job.status !== 'succeeded') return;
    setTracked(null);
    if (sessionStorage.getItem(storageKey) !== job.id) return;
    sessionStorage.removeItem(storageKey);
    onSuccess(job);
  }, [job, onSuccess, storageKey]);

  async function submit(
    kind: GenerationJobKind,
    request: object,
    send: (key: string) => Promise<ApiResponse<GenerationJobAccepted>>,
  ) {
    setSubmitting(true);
    setSubmissionError(null);
    try {
      const response = await send(keyFor(kind, { scope, ...request }));
      if (response.data) {
        const { job_id } = response.data;
        keyFor.clear(kind, { scope, ...request });
        sessionStorage.setItem(storageKey, job_id);
        setTracked({ scope, id: job_id });
      } else {
        setSubmissionError(response.error?.message ?? 'Could not submit generation job.');
      }
      return response;
    } finally {
      setSubmitting(false);
    }
  }

  return {
    id,
    job,
    submit,
    busy: submitting || Boolean(id && !progress.error && (!job || job.status === 'queued' || job.status === 'running')),
    error: submissionError ?? (id ? progress.error ?? job?.error?.message ?? null : null),
  };
}
