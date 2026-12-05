import { useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import TimelineForm from '../components/TimelineForm';
import { useConnection } from '../hooks/useConnection';
import { useGenerationKey } from '../hooks/useGenerationKey';
import { extendTimeline, generateExtensionSkeleton, getTimeline } from '../services/api';
import type { ErrorResponse, Timeline, TimelineExtensionRequest } from '../types';

function ExtendTimelinePage() {
  const { timelineId } = useParams<{ timelineId: string }>();
  const navigate = useNavigate();
  const { requireConnection } = useConnection();
  const generationKey = useGenerationKey();

  const [timeline, setTimeline] = useState<Timeline | null>(null);
  const [loadError, setLoadError] = useState<ErrorResponse | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<ErrorResponse | null>(null);

  useEffect(() => {
    if (!timelineId) return;
    let disposed = false;
    setTimeline(null);
    setLoadError(null);
    getTimeline(timelineId)
      .then(response => {
        if (disposed) return;
        if (response.error) setLoadError(response.error);
        else if (response.data) setTimeline(response.data);
      })
      .catch(() => {
        if (!disposed) setLoadError({ error: 'UnknownError', message: 'Failed to load timeline.' });
      });
    return () => { disposed = true; };
  }, [timelineId]);

  const handleSubmit = async (request: TimelineExtensionRequest, review: boolean) => {
    const kind = review ? 'generate-extension-skeleton' : 'extend-timeline';
    const key = generationKey(kind, request);
    if (!(await requireConnection())) return;
    setIsLoading(true);
    setError(null);
    try {
      const response = review
        ? await generateExtensionSkeleton(request, key)
        : await extendTimeline(request, key);
      if (response.error) setError(response.error);
      else if (response.data) navigate(`/jobs/${response.data.job_id}`);
    } catch {
      setError({ error: 'UnknownError', message: 'An unexpected error occurred while starting the extension.' });
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-vellum">
      <main className="container mx-auto px-4 py-12">
        <nav className="max-w-4xl mx-auto mb-4 font-mono text-[9px] tracking-wider text-faint">
          <Link to="/library" className="hover:text-gold-dim transition-colors">Library</Link>
          <span className="mx-1.5 text-faint/50">›</span>
          <Link to={`/reports/${timelineId}`} className="hover:text-gold-dim transition-colors">Timeline</Link>
          <span className="mx-1.5 text-faint/50">›</span>
          <span className="text-dim">Extend</span>
        </nav>

        {loadError && (
          <p role="alert" className="max-w-4xl mx-auto font-body text-sm text-rubric">{loadError.message}</p>
        )}
        {!timeline && !loadError && (
          <p className="max-w-4xl mx-auto font-mono text-xs text-dim tracking-widest uppercase animate-pulse">
            Loading chronicle…
          </p>
        )}
        {timeline && <TimelineForm mode="extend" timeline={timeline} onSubmit={handleSubmit} isLoading={isLoading} />}

        {error && (
          <div role="alert" className="max-w-4xl mx-auto mt-4 border border-rubric-dim p-3">
            <p className="font-mono text-[10px] tracking-widest uppercase text-rubric mb-1">Extension Error</p>
            <p className="font-body text-dim text-sm">{error.message}</p>
          </div>
        )}
      </main>
    </div>
  );
}

export default ExtendTimelinePage;
