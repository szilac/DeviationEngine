import type { GenerationJob, GenerationJobKind, GenerationStage, GenerationStageName } from '../types';

export const jobKindLabel: Record<GenerationJobKind, string> = {
  'generate-timeline': 'New timeline',
  'extend-timeline': 'Timeline extension',
  'generate-skeleton': 'New skeleton',
  'generate-from-skeleton': 'Report from skeleton',
  'generate-extension-skeleton': 'Extension skeleton',
  'extend-from-skeleton': 'Extension from skeleton',
  'generate-ripple-map': 'Ripple map',
  'extend-ripple-map': 'Ripple map extension',
  'generate-novella': 'Novella',
  'continue-novella': 'Novella continuation',
  'generate-audio': 'Audio narration',
  'generate-audio-script': 'Audio script',
  'generate-image-prompts': 'Image prompts',
  'generate-images': 'Images',
  'generate-character-profile': 'Character profile',
  notebooklm: 'NotebookLM',
};

export const stageLabel: Record<GenerationStageName, string> = {
  context: 'Historical context',
  historian: 'Historical analysis',
  skeleton: 'Skeleton events',
  skeleton_historian: 'Skeleton analysis',
  storyteller: 'Narrative prose',
  generate: 'Generate',
  synthesize: 'Synthesize audio',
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
  if (job.notebooklm_phase) return statusLabel(job.notebooklm_phase);
  const stages = orderedStages(job);
  const current = stages.find(([, stage]) => stage.status === 'running')
    ?? stages.reverse().find(([, stage]) => stage.status !== 'pending' && stage.status !== 'skipped');
  return current ? stageLabel[current[0]] : '—';
}

export function jobResultUrl(job: GenerationJob): string | null {
  if (job.kind === 'notebooklm') {
    return job.timeline_id ? `/reports/${job.timeline_id}?audio=notebooklm&notebookJob=${job.id}` : null;
  }
  switch (job.kind) {
    case 'generate-ripple-map':
    case 'extend-ripple-map':
      return job.timeline_id && job.result_id ? `/ripple-map/${job.timeline_id}` : null;
    case 'generate-novella':
    case 'continue-novella':
      return job.timeline_id && job.result_id ? `/reports/${job.timeline_id}?novella=${job.result_id}` : null;
    case 'generate-audio-script':
      return job.timeline_id && job.result_id ? `/reports/${job.timeline_id}?audio=${job.result_id}` : null;
    case 'generate-audio':
      return job.timeline_id && job.subject_id && job.result_id
        ? `/reports/${job.timeline_id}?audio=${job.subject_id}&audioFile=${job.result_id}` : null;
    case 'generate-image-prompts':
      return job.timeline_id && job.generation_id && job.result_id
        ? `/reports/${job.timeline_id}?generation=${job.generation_id}&imagePrompt=${job.result_id}` : null;
    case 'generate-images':
      return job.timeline_id && job.generation_id && job.result_id
        ? `/reports/${job.timeline_id}?generation=${job.generation_id}&view=images` : null;
    case 'generate-character-profile':
      return job.timeline_id && job.subject_id && job.result_id
        ? `/reports/${job.timeline_id}?character=${job.subject_id}&profile=${job.result_id}` : null;
  }
  if (job.timeline_id && job.generation_id) {
    return `/reports/${job.timeline_id}?generation=${job.generation_id}`;
  }
  if (job.skeleton_id && ['generate-skeleton', 'generate-extension-skeleton'].includes(job.kind)) {
    return `/skeleton-workflow?id=${job.skeleton_id}`;
  }
  return null;
}

export function statusLabel(status: string): string {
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
