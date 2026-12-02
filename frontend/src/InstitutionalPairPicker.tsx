import "./institutional-pair-picker.css";

export type InstitutionalPairOption = {
  value: string;
  label: string;
  group?: string;
};

export function InstitutionalPairPicker({
  value,
  options,
  onChange,
  disabled,
}: {
  value: string;
  options: readonly InstitutionalPairOption[];
  onChange: (value: string) => void;
  disabled?: boolean;
}) {
  const groups: { label?: string; options: InstitutionalPairOption[] }[] = [];
  for (const option of options) {
    const previous = groups.at(-1);
    if (previous && previous.label === option.group) {
      previous.options.push(option);
    } else {
      groups.push({ label: option.group, options: [option] });
    }
  }

  return (
    <label className="institutional-pair-picker">
      <span>Trading pair</span>
      <select
        aria-label="Trading pair"
        value={value}
        disabled={disabled}
        onChange={(event) => onChange(event.target.value)}
      >
        {groups.flatMap(({ label, options }) => {
          const choices = options.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ));
          return label ? (
            <optgroup key={options[0].value} label={label}>
              {choices}
            </optgroup>
          ) : (
            choices
          );
        })}
      </select>
    </label>
  );
}
