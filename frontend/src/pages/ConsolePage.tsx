import { useConnection } from '../hooks/useConnection';
import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import TimelineForm from '../components/TimelineForm';
import { useGenerationKey } from '../hooks/useGenerationKey';
import { generateTimeline, generateSkeleton } from '../services/api';
import type { TimelineCreationRequest, ErrorResponse } from '../types';

function ConsolePage() {
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<ErrorResponse | null>(null);
  const generationKey = useGenerationKey();
  const { requireConnection } = useConnection();

  const navigate = useNavigate();

  const handleSubmit = async (request: TimelineCreationRequest, review: boolean) => {
    const kind = review ? 'generate-skeleton' : 'generate-timeline';
    const key = generationKey(kind, request);
    if (!(await requireConnection())) return;
    setIsLoading(true);
    setError(null);
    try {
      const response = review ? await generateSkeleton(request, key) : await generateTimeline(request, key);
      if (response.error) {
        setError(response.error);
      } else if (response.data) {
        navigate(`/jobs/${response.data.job_id}`);
      }
    } catch {
      setError({ error: 'GenerationError', message: 'An unexpected error occurred while starting the generation. Please try again.' });
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-vellum">
      <main className="container mx-auto px-4 py-12">
        <TimelineForm mode="create" onSubmit={handleSubmit} isLoading={isLoading} />

        {/* Error Toast */}
        {error && (
          <div
            role="alert"
            className="fixed top-4 right-4 z-50 bg-parchment border border-rubric text-ink px-6 py-4 shadow-[var(--shadow-rubric)] max-w-md corner-brackets"
          >
            <div className="flex items-start gap-3">
              <span className="font-mono text-rubric text-sm shrink-0">ERR</span>
              <div className="flex-1">
                <h4 className="font-mono text-[10px] tracking-widest uppercase text-rubric mb-1">
                  {error.error}
                </h4>
                <p className="font-body text-sm text-ink/80">{error.message}</p>
              </div>
              <button
                onClick={() => setError(null)}
                className="text-dim hover:text-ink transition-colors font-mono text-lg leading-none"
                aria-label="Dismiss error"
              >
                ×
              </button>
            </div>
          </div>
        )}
      </main>
    </div>
  );
}

export default ConsolePage;
