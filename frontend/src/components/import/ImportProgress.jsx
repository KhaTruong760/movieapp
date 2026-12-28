// The card that shows how far an import has come: a progress bar and a
// count of rows for each result.

// What each job status is called on screen.
const STATUS_LABELS = {
    pending: "Waiting to start",
    running: "Importing",
    completed: "Finished",
    failed: "Stopped",
};

// One small box per row result, in the order they are shown.
const COUNT_BOXES = [
    { status: "matched", label: "Added", colorClass: "text-accent" },
    { status: "ambiguous", label: "Need your choice", colorClass: "text-text" },
    { status: "failed", label: "Not found", colorClass: "text-danger" },
    { status: "skipped", label: "Skipped (TV)", colorClass: "text-muted" },
];

function ImportProgress({ progress, onStartNewImport }) {
    let percentDone = 0;
    if (progress.total_rows > 0) {
        percentDone = Math.round((progress.processed_rows / progress.total_rows) * 100);
    }

    const isFinished = progress.status === "completed" || progress.status === "failed";
    const statusLabel = STATUS_LABELS[progress.status] || progress.status;

    let barColorClass = "bg-accent";
    if (progress.status === "failed") {
        barColorClass = "bg-danger";
    }

    return (
        <section className="bg-surface border border-border rounded-xl p-5 mb-8">
            <div className="flex items-start justify-between gap-4 flex-wrap mb-4">
                <div className="min-w-0">
                    <p className="font-semibold truncate">{progress.original_filename || "Your file"}</p>
                    <p className="text-sm text-muted">
                        {statusLabel} · {progress.processed_rows} of {progress.total_rows} rows
                    </p>
                </div>
                {isFinished && (
                    <button
                        type="button"
                        onClick={onStartNewImport}
                        className="bg-accent text-bg text-sm font-medium px-4 py-2 rounded-full hover:bg-accent-hover transition-colors"
                    >
                        Import another file
                    </button>
                )}
            </div>

            <div
                className="h-2.5 w-full bg-surface-2 rounded-full overflow-hidden"
                role="progressbar"
                aria-valuemin={0}
                aria-valuemax={100}
                aria-valuenow={percentDone}
                aria-label="Import progress"
            >
                <div
                    className={`h-full ${barColorClass} rounded-full transition-all duration-500`}
                    style={{ width: `${percentDone}%` }}
                />
            </div>

            {progress.error_message && (
                <p className="mt-4 text-sm text-danger">{progress.error_message}</p>
            )}

            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 mt-5">
                {COUNT_BOXES.map((box) => (
                    <div key={box.status} className="bg-surface-2 rounded-lg px-4 py-3">
                        <p className={`text-xl font-bold ${box.colorClass}`}>{progress.row_counts[box.status]}</p>
                        <p className="text-xs text-muted">{box.label}</p>
                    </div>
                ))}
            </div>
        </section>
    );
}

export default ImportProgress;
