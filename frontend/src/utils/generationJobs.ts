import type { GenerationJob, GenerationJobKind, GenerationStage, GenerationStageName } from '../types';

export const jobKindLabel: Record<GenerationJobKind, string> = {
  'generate-timeline': 'New timeline',
  'extend-timeline': 'Timeline extension',
  'generate-skeleton': 'New skeleton',
  'generate-from-skeleton': 'Report from skeleton',
  'generate-extension-skeleton': 'Extension skeleton',
  'extend-from-skeleton': 'Extension from skeleton',
};

export const stageLabel: Record<GenerationStageName, string> = {
  context: 'Historical context',
  historian: 'Historical analysis',
  skeleton: 'Skeleton events',
  skeleton_historian: 'Skeleton analysis',
  storyteller: 'Narrative prose',
  save: 'Save to Library',
  world_state: 'World state',
  indexing: 'Search indexing',
};

export function orderedStages(job: GenerationJob): [GenerationStageName, GenerationStage][] {
  return (Object.keys(stageLabel) as GenerationStageName[]).flatMap(name => {
    const stage = job.stages[name];
    return stage ? [[name, stage]] : [];
  });
}

export function currentStage(job: GenerationJob): string {
  const stages = orderedStages(job);
  const current = stages.find(([, stage]) => stage.status === 'running')
    ?? stages.reverse().find(([, stage]) => stage.status !== 'pending' && stage.status !== 'skipped');
  return current ? stageLabel[current[0]] : '—';
}

export function jobResultUrl(job: GenerationJob): string | null {
  if (job.timeline_id && job.generation_id) {
    return `/reports/${job.timeline_id}?generation=${job.generation_id}`;
  }
  if (job.skeleton_id && ['generate-skeleton', 'generate-extension-skeleton'].includes(job.kind)) {
    return `/skeleton-workflow?id=${job.skeleton_id}&job=${job.id}`;
  }
  return null;
}

export function statusLabel(status: GenerationJob['status'] | GenerationStage['status']): string {
  return status.charAt(0).toUpperCase() + status.slice(1);
}

export function statusColor(status: GenerationJob['status'] | GenerationStage['status']): string {
  if (status === 'failed' || status === 'interrupted') return 'text-rubric';
  if (status === 'succeeded' || status === 'completed') return 'text-success';
  if (status === 'running') return 'text-gold';
  return 'text-dim';
}

export function jobDuration(job: GenerationJob): string {
  if (!job.started_at) return '—';
  const end = job.finished_at ? Date.parse(job.finished_at) : Date.now();
  const seconds = Math.max(0, Math.floor((end - Date.parse(job.started_at)) / 1000));
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor(seconds / 60) % 60;
  const remainder = seconds % 60;
  if (hours > 0) return `${hours}h ${minutes}m`;
  return minutes > 0 ? `${minutes}m ${remainder}s` : `${remainder}s`;
}
