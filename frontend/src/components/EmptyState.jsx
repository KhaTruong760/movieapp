// Shown when a list page has nothing in it yet
function EmptyState({ title, text }) {
    return (
        <div className="text-center py-16 bg-surface border border-border rounded-xl max-w-xl mx-auto">
            <h3 className="text-xl font-semibold mb-2">{title}</h3>
            <p className="text-muted">{text}</p>
        </div>
    );
}

export default EmptyState;
