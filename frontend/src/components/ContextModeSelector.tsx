import type { ContextMode } from '../types';
import { smartSearchBlock, useCapabilities } from '../hooks/useCapabilities';
import CapabilityNotice from './CapabilityNotice';

const OPTIONS: { value: ContextMode; title: string; description: string }[] = [
  { value: 'auto', title: 'Auto', description: 'Smart Search when it is available, otherwise Full Context. The report says which was used.' },
  { value: 'rag', title: 'Smart Search', description: 'Retrieves only the relevant passages (far fewer tokens). Needs Google embeddings and an up-to-date index.' },
  { value: 'full', title: 'Full Context', description: 'Sends every historical report for the period. Nothing to set up; slower and costlier.' },
];

interface ContextModeSelectorProps {
  value: ContextMode | undefined;
  onChange: (mode: ContextMode) => void;
  disabled?: boolean;
  /** Where the choice is made, for the radio group's name. */
  name: string;
}

export default function ContextModeSelector({ value, onChange, disabled, name }: ContextModeSelectorProps) {
  const { capabilities } = useCapabilities();
  const block = smartSearchBlock(capabilities);

  return (
    <fieldset className="space-y-2" disabled={disabled}>
      <legend className="font-mono text-[10px] tracking-widest uppercase text-dim mb-2">Context mode</legend>
      <div className="grid grid-cols-1 md:grid-cols-3 gap-2">
        {OPTIONS.map((option) => {
          const selected = value === option.value;
          return (
            <label
              key={option.value}
              className={`block p-3 border cursor-pointer transition-colors ${
                selected ? 'border-gold bg-surface/50' : 'border-border bg-surface/20 hover:border-gold-dim'
              } ${disabled ? 'opacity-50 cursor-not-allowed' : ''}`}
            >
              <input
                type="radio"
                name={name}
                value={option.value}
                checked={selected}
                onChange={() => onChange(option.value)}
                className="sr-only"
              />
              <span className="block font-display text-sm text-ink mb-0.5">{option.title}</span>
              <span className="block font-body text-xs text-dim">{option.description}</span>
            </label>
          );
        })}
      </div>
      {value === 'rag' && block && (
        <CapabilityNotice reason={`Smart Search is not available: ${block.reason}`} setup={block.setup} />
      )}
      {value === 'auto' && block && (
        <p className="font-caption text-xs text-dim">Auto will use Full Context now: {block.reason}</p>
      )}
    </fieldset>
  );
}
