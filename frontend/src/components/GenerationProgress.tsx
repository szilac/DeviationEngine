import type { GenerationJob } from '../types';
import { orderedStages, stageLabel, statusColor, statusLabel } from '../utils/generationJobs';

export default function GenerationProgress({ job }: { job: GenerationJob }) {
  return (
    <ol aria-label="Generation stages" className="divide-y divide-border border-y border-border">
      {orderedStages(job).map(([name, stage]) => {
        const status = stage.status === 'running' && job.status === 'interrupted'
          ? 'interrupted'
          : stage.status;

        return (
          <li key={name} className="py-3">
            <div className="flex items-baseline justify-between gap-4">
              <span className="font-body text-ink">{stageLabel[name]}</span>
              <span className={`font-mono text-xs ${statusColor(status)}`}>{statusLabel(status)}</span>
            </div>
            {stage.error && <p className="mt-1 text-sm text-rubric">{stage.error}</p>}
          </li>
        );
      })}
    </ol>
  );
}
