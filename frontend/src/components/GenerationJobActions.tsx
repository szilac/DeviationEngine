import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useConnection } from '../hooks/useConnection';
import { retryGenerationJob } from '../services/api';
import type { GenerationJob } from '../types';
import { jobResultUrl, orderedStages } from '../utils/generationJobs';

interface Props {
  job: GenerationJob;
  onRetry: (queued: GenerationJob) => void;
}

export default function GenerationJobActions({ job, onRetry }: Props) {
  const [retrying, setRetrying] = useState(false);
  const [retryError, setRetryError] = useState<string | null>(null);
  const { requireConnection } = useConnection();
  const result = jobResultUrl(job);
  const canRetry = job.kind !== 'notebooklm' && (job.status === 'failed' || job.status === 'interrupted');
  const message = job.error?.message ?? orderedStages(job)
    .flatMap(([, stage]) => stage.error ? [stage.error] : []).join(' ');

  async function retry() {
    setRetryError(null);
    setRetrying(true);
    try {
      if (job.error?.code === 'not_connected' && !(await requireConnection(job.kind === 'generate-audio' ? 'google' : undefined))) return;
      const response = await retryGenerationJob(job.id);
      if (response.data) onRetry(response.data);
      else setRetryError(response.error?.message ?? 'Could not retry this job.');
    } finally {
      setRetrying(false);
    }
  }

  return (
    <div className="flex flex-wrap items-baseline gap-x-4 gap-y-2 text-sm">
      {result && <Link to={result} className="text-gold underline underline-offset-4">{job.kind === 'notebooklm' ? 'Open Audio Studio' : 'Open result'}</Link>}
      {canRetry && (
        <button
          type="button"
          className="text-gold underline underline-offset-4 disabled:opacity-50"
          disabled={retrying}
          onClick={retry}
        >
          {retrying ? 'Retrying…' : 'Retry'}
        </button>
      )}
      {message && (
        <details className="basis-full">
          <summary className="cursor-pointer text-rubric">Show error</summary>
          <p className="mt-1 text-rubric">{message}</p>
        </details>
      )}
      {retryError && <p role="alert" className="basis-full text-rubric">{retryError}</p>}
    </div>
  );
}
