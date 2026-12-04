interface ManuscriptToggleProps {
  checked: boolean;
  onChange: () => void;
  disabled?: boolean;
  label: string;
}

export default function ManuscriptToggle({ checked, onChange, disabled, label }: ManuscriptToggleProps) {
  return (
    <button
      type="button"
      onClick={onChange}
      disabled={disabled}
      aria-label={label}
      aria-pressed={checked}
      className={`relative w-10 h-5 border transition-colors shrink-0
        ${checked ? 'border-gold bg-gold/10' : 'border-border bg-transparent'}
        ${disabled ? 'opacity-50 cursor-not-allowed' : 'cursor-pointer'}`}
    >
      <span
        className={`absolute top-1 w-3 h-3 transition-all duration-200
          ${checked ? 'left-5 bg-gold' : 'left-1 bg-faint'}`}
      />
    </button>
  );
}
