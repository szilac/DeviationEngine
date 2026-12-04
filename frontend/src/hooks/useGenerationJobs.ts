import { useEffect, useState } from 'react';
import { useLocation } from 'react-router-dom';
import { getGenerationJobs } from '../services/api';
import type { GenerationJob, GenerationJobStatus } from '../types';

export function useGenerationJobs(status?: GenerationJobStatus) {
  const { key } = useLocation();
  const [jobs, setJobs] = useState<GenerationJob[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let disposed = false;
    let timer: number | undefined;

    async function refresh() {
      const response = await getGenerationJobs(status);
      if (disposed) return;
      if (response.data) setJobs(response.data);
      setError(response.error?.message ?? null);
      timer = window.setTimeout(refresh, 3000);
    }

    void refresh();
    return () => {
      disposed = true;
      window.clearTimeout(timer);
    };
  }, [key, status]);

  return { jobs, error };
}
