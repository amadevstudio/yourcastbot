interface Props {
  checked: boolean;
  onChange: (checked: boolean) => void;
  disabled?: boolean;
}

/** Inside a <label>: its words are the switch's name. */
export function Switch({ checked, onChange, disabled }: Props) {
  return (
    <input
      type="checkbox"
      role="switch"
      checked={checked}
      disabled={disabled}
      onChange={(event) => onChange(event.target.checked)}
      className="relative h-7 w-12 shrink-0 cursor-pointer appearance-none rounded-full bg-ink-soft transition-colors before:absolute before:start-1 before:top-1 before:size-5 before:rounded-full before:bg-paper before:transition-[inset-inline-start] checked:bg-brand checked:before:start-6 disabled:opacity-50"
    />
  );
}
