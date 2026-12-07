import type { ConnectionSource } from '../types';

const labels: Record<ConnectionSource, string> = {
  saved: 'Saved',
  env: 'From environment',
  none: 'Not set',
};

export default function ConnectionSourceBadge({ source }: { source: ConnectionSource }) {
  return (
    <span className={`border border-border px-1.5 py-0.5 font-mono text-xs ${source === 'none' ? 'text-faint' : 'text-success'}`}>
      {labels[source]}
    </span>
  );
}
