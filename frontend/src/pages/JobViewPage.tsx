import { Link, useParams } from 'react-router-dom';
import GenerationJobActions from '../components/GenerationJobActions';
import GenerationProgress from '../components/GenerationProgress';
import InkTitle from '../components/layout/InkTitle';
import { useGenerationProgress } from '../hooks/useGenerationProgress';
import { jobKindLabel, statusColor, statusLabel } from '../utils/generationJobs';

export default function JobViewPage() {
  const { jobId = '' } = useParams<{ jobId: string }>();
  const { job, error, reconnecting, refresh } = useGenerationProgress(jobId);

  return (
    <section className="mx-auto max-w-3xl px-6 py-10" aria-label="Generation job">
      <Link to="/jobs" className="text-sm text-gold underline underline-offset-4">All jobs</Link>
      <InkTitle className="mb-2 mt-4 font-display text-3xl text-ink">
        {job ? job.label : 'Generation job'}
      </InkTitle>
      {error && (
        <div className="flex items-baseline gap-4 text-sm">
          <p role="alert" className="text-rubric">{error}</p>
          <button type="button" className="text-gold underline" onClick={() => refresh()}>Reload job</button>
        </div>
      )}
      {!job && !error && <p role="status" className="text-dim">Loading job…</p>}
      {job && (
        <>
          <div className="mb-6 flex flex-wrap items-baseline justify-between gap-3">
            <p className="text-dim">{jobKindLabel[job.kind]}</p>
            <p role="status" className={`font-mono text-sm ${statusColor(job.status)}`}>
              {statusLabel(job.status)}
            </p>
          </div>
          <GenerationProgress job={job} />
          {reconnecting && <p role="status" className="mt-3 text-sm text-dim">Reconnecting to job…</p>}
          <div className="mt-6">
            <GenerationJobActions job={job} onRetry={refresh} />
          </div>
        </>
      )}
    </section>
  );
}
