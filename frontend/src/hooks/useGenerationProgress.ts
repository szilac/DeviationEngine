import { useEffect, useState } from 'react';
import { generationJobEventsUrl, getGenerationJob } from '../services/api';
import type { GenerationJob } from '../types';

export function useGenerationProgress(jobId: string) {
  const [job, setJob] = useState<GenerationJob | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [reconnecting, setReconnecting] = useState(false);
  const [revision, setRevision] = useState(0);

  useEffect(() => {
    if (!jobId) return;
    let disposed = false;
    let events: EventSource | undefined;
    let retryTimer: number | undefined;

    function connect() {
      events = new EventSource(generationJobEventsUrl(jobId));
      events.onmessage = ({ data }) => {
        if (disposed) return;
        const { job: updated } = JSON.parse(data) as { job: GenerationJob };
        setJob(updated);
        setReconnecting(false);
        if (updated.status !== 'queued' && updated.status !== 'running') events?.close();
      };
      events.onerror = () => {
        if (disposed) return;
        setReconnecting(true);
        if (events?.readyState === EventSource.CLOSED) {
          retryTimer = window.setTimeout(connect, 3000);
        }
      };
    }

    async function load() {
      const response = await getGenerationJob(jobId);
      if (disposed) return;
      setError(response.error?.message ?? null);
      if (response.data) {
        setJob(response.data);
        if (response.data.status === 'queued' || response.data.status === 'running') connect();
      }
    }

    void load();
    return () => {
      disposed = true;
      events?.close();
      window.clearTimeout(retryTimer);
    };
  }, [jobId, revision]);

  function refresh(queued?: GenerationJob) {
    if (queued) setJob(queued);
    setError(null);
    setReconnecting(false);
    setRevision(previous => previous + 1);
  }

  return { job, error, reconnecting, refresh };
}
