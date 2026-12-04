import { Link, useNavigate } from 'react-router-dom';
import GenerationJobActions from '../components/GenerationJobActions';
import InkTitle from '../components/layout/InkTitle';
import { useGenerationJobs } from '../hooks/useGenerationJobs';
import { currentStage, jobDuration, jobKindLabel, statusColor, statusLabel } from '../utils/generationJobs';

export default function JobsPage() {
  const { jobs, error } = useGenerationJobs();
  const navigate = useNavigate();

  return (
    <section className="mx-auto max-w-7xl px-6 py-10" aria-label="Generation jobs">
      <InkTitle className="font-display text-3xl text-ink">Generation jobs</InkTitle>
      {error && <p role="alert" className="mt-4 text-sm text-rubric">{error}</p>}
      {!jobs && !error && <p role="status" className="mt-4 text-dim">Loading jobs…</p>}
      {jobs?.length === 0 && <p className="mt-4 text-dim">No generation jobs yet.</p>}
      {!!jobs?.length && (
        <div className="mt-6 overflow-x-auto border-y border-border">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-border bg-parchment font-mono text-xs text-dim">
              <tr>
                <th scope="col" className="px-3 py-3">Premise or timeline</th>
                <th scope="col" className="px-3 py-3">Kind</th>
                <th scope="col" className="px-3 py-3">Status</th>
                <th scope="col" className="px-3 py-3">Stage</th>
                <th scope="col" className="px-3 py-3">Started</th>
                <th scope="col" className="px-3 py-3">Duration</th>
                <th scope="col" className="px-3 py-3">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {jobs.map(job => (
                <tr key={job.id} className="align-top">
                  <th scope="row" className="min-w-52 px-3 py-3 font-normal">
                    <Link to={`/jobs/${job.id}`} className="text-ink underline underline-offset-4 hover:text-gold">
                      {job.label}
                    </Link>
                  </th>
                  <td className="min-w-32 px-3 py-3 text-dim">{jobKindLabel[job.kind]}</td>
                  <td className={`px-3 py-3 ${statusColor(job.status)}`}>{statusLabel(job.status)}</td>
                  <td className="min-w-28 px-3 py-3 text-dim">{currentStage(job)}</td>
                  <td className="whitespace-nowrap px-3 py-3 text-dim">
                    {job.started_at
                      ? <time dateTime={job.started_at}>{new Date(job.started_at).toLocaleString()}</time>
                      : '—'}
                  </td>
                  <td className="whitespace-nowrap px-3 py-3 text-dim">{jobDuration(job)}</td>
                  <td className="min-w-40 px-3 py-3">
                    <GenerationJobActions
                      job={job}
                      onRetry={queued => navigate(`/jobs/${queued.id}`)}
                    />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
