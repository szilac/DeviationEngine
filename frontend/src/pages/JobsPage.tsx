import { useEffect, useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { ChevronRight } from 'lucide-react';
import GenerationJobActions from '../components/GenerationJobActions';
import InkTitle from '../components/layout/InkTitle';
import { useGenerationJobs } from '../hooks/useGenerationJobs';
import type { GenerationJob, GenerationJobStatus } from '../types';
import { currentStage, jobDuration, jobKindLabel, statusColor, statusLabel } from '../utils/generationJobs';

const statuses: GenerationJobStatus[] = ['queued', 'running', 'succeeded', 'failed', 'interrupted'];

interface TimelineGroup {
  id: string;
  name: string;
  jobs: GenerationJob[];
  activity: number;
  running: number;
  failed: number;
  interrupted: number;
}

function jobActivity(job: GenerationJob) {
  return Math.max(...[
    job.created_at, job.started_at, job.finished_at, job.updated_at,
    ...Object.values(job.stages).flatMap(stage => [stage?.started_at, stage?.finished_at]),
  ].map(value => value ? Date.parse(value) : 0));
}

function groupJobs(jobs: GenerationJob[]) {
  const groups = new Map<string, TimelineGroup>();
  for (const job of jobs) {
    const id = job.timeline_id ?? 'unsaved';
    let group = groups.get(id);
    if (!group) {
      group = {
        id,
        name: job.timeline_id ? job.timeline_name || job.label : 'Unsaved',
        jobs: [],
        activity: 0,
        running: 0,
        failed: 0,
        interrupted: 0,
      };
      groups.set(id, group);
    }
    group.jobs.push(job);
    group.activity = Math.max(group.activity, jobActivity(job));
    if (job.status === 'running') group.running++;
    if (job.status === 'failed') group.failed++;
    if (job.status === 'interrupted') group.interrupted++;
  }
  return [...groups.values()].sort((first, second) => second.activity - first.activity);
}

function JobTable({ jobs }: { jobs: GenerationJob[] }) {
  const navigate = useNavigate();
  return (
    <div className="overflow-x-auto border-t border-border">
      <table className="w-full text-left text-sm">
        <thead className="border-b border-border bg-parchment font-mono text-xs text-dim">
          <tr>
            <th scope="col" className="px-3 py-3">Job</th>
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
              <th scope="row" className="min-w-52 px-3 py-3 font-normal text-ink">
                {job.kind === 'notebooklm' ? job.label : (
                  <Link to={`/jobs/${job.id}`} className="underline underline-offset-4 hover:text-gold">
                    {job.label}
                  </Link>
                )}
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
                <GenerationJobActions job={job} onRetry={queued => navigate(`/jobs/${queued.id}`)} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function JobsPage() {
  const { jobs, error } = useGenerationJobs(undefined, true);
  const [filter, setFilter] = useState<GenerationJobStatus | ''>('');
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const groups = useMemo(() => groupJobs(jobs ?? []), [jobs]);
  useEffect(() => {
    setExpanded(previous => {
      const added = groups.filter(group => previous[group.id] === undefined);
      if (!added.length) return previous;
      return { ...previous, ...Object.fromEntries(added.map(group => [group.id, group.running > 0])) };
    });
  }, [groups]);
  const visible = groups.flatMap(group => {
    const rows = filter ? group.jobs.filter(job => job.status === filter) : group.jobs;
    return rows.length ? [{ group, rows }] : [];
  });

  return (
    <section className="mx-auto max-w-7xl px-6 py-10" aria-label="Generation jobs">
      <div className="flex flex-wrap items-baseline justify-between gap-4">
        <InkTitle className="font-display text-3xl text-ink">Generation jobs</InkTitle>
        <label className="flex items-center gap-2 text-sm text-dim">
          Status
          <select
            className="border border-border bg-surface px-2 py-1 text-ink"
            value={filter}
            onChange={event => {
              const next = statuses.find(status => status === event.target.value);
              setFilter(next ?? '');
            }}
          >
            <option value="">All statuses</option>
            {statuses.map(status => <option key={status} value={status}>{statusLabel(status)}</option>)}
          </select>
        </label>
      </div>
      {error && <p role="alert" className="mt-4 text-sm text-rubric">{error}</p>}
      {!jobs && !error && <p role="status" className="mt-4 text-dim">Loading jobs…</p>}
      {jobs && !visible.length && (
        <p className="mt-4 text-dim">{filter ? 'No jobs match this status.' : 'No generation jobs yet.'}</p>
      )}
      <div className="mt-6 space-y-3">
        {visible.map(({ group, rows }) => {
          const open = expanded[group.id] ?? group.running > 0;
          const time = new Date(group.activity);
          return (
            <section key={group.id} className="border border-border bg-surface">
              <h2>
                <button
                  type="button"
                  aria-expanded={open}
                  aria-controls={`jobs-group-${group.id}`}
                  onClick={() => setExpanded(previous => ({ ...previous, [group.id]: !open }))}
                  className="flex w-full flex-wrap items-center gap-x-4 gap-y-1 px-3 py-3 text-left"
                >
                  <ChevronRight className={`size-4 shrink-0 text-gold ${open ? 'rotate-90' : ''}`} aria-hidden />
                  <span className="flex-1 font-display text-lg text-ink">{group.name}</span>
                  <time className="text-sm text-dim" dateTime={time.toISOString()}>{time.toLocaleString()}</time>
                  <span className="font-mono text-xs text-dim">
                    {group.running} running · {group.failed} failed · {group.interrupted} interrupted
                  </span>
                </button>
              </h2>
              <div id={`jobs-group-${group.id}`} hidden={!open}>
                {open && <JobTable jobs={rows} />}
              </div>
            </section>
          );
        })}
      </div>
    </section>
  );
}
