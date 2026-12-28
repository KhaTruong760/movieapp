import { FiAlertTriangle } from "react-icons/fi";
import useImportRows from "./useImportRows";
import PageButtons from "./PageButtons";

// The rows that could not be imported, with the reason for each, so the
// user knows which movies to add by hand.
function FailedRowList({ jobId, failedCount }) {
    const rowsPage = useImportRows(jobId, "failed", failedCount);

    if (failedCount === 0) {
        return null;
    }

    return (
        <section className="mb-8">
            <h3 className="flex items-center gap-2 text-lg font-semibold mb-1">
                <FiAlertTriangle className="text-danger" />
                Rows that could not be imported
            </h3>
            <p className="text-sm text-muted mb-4">
                You can still add these movies yourself with the search bar.
            </p>

            {rowsPage.errorMessage && <p className="mb-4 text-sm text-danger">{rowsPage.errorMessage}</p>}

            <div className="bg-surface border border-border rounded-xl divide-y divide-border">
                {rowsPage.rows.map((row) => (
                    <div key={row.row_no} className="px-4 py-3 text-sm">
                        <p>
                            <span className="text-muted">Row {row.row_no}: </span>
                            <span className="font-semibold">{row.raw_title}</span>
                            {row.raw_year && <span className="text-muted"> ({row.raw_year})</span>}
                        </p>
                        {row.error_message && <p className="text-xs text-muted mt-0.5">{row.error_message}</p>}
                    </div>
                ))}
            </div>

            <PageButtons rowsPage={rowsPage} />
        </section>
    );
}

export default FailedRowList;
