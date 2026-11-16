// The "Sort by:" dropdown shown in page headers.
// "options" is a list of { value, label }.
function SortSelect({ value, onChange, options }) {
    return (
        <label className="flex items-center gap-2 text-sm text-muted">
            Sort by:
            <select
                value={value}
                onChange={(e) => onChange(e.target.value)}
                className="bg-surface-2 border border-border rounded-lg px-3 py-1.5 text-sm text-text focus:outline-none focus:border-accent"
            >
                {options.map((option) => (
                    <option key={option.value} value={option.value}>
                        {option.label}
                    </option>
                ))}
            </select>
        </label>
    );
}

export default SortSelect;
