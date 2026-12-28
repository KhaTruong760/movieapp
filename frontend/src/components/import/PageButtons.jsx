// "Previous" and "Next" buttons under a list of import rows, with
// "Showing 21-40 of 57" in between. Takes what useImportRows returns.
function PageButtons({ rowsPage }) {
    // Nothing to page through when everything fits on one page.
    if (!rowsPage.hasPreviousPage && !rowsPage.hasNextPage) {
        return null;
    }

    const firstShown = rowsPage.offset + 1;
    const lastShown = rowsPage.offset + rowsPage.rows.length;

    const buttonClass = "px-4 py-1.5 rounded-full text-sm border border-border text-text hover:border-accent disabled:opacity-40 disabled:hover:border-border transition-colors";

    return (
        <div className="flex items-center justify-between gap-4 mt-4">
            <button
                type="button"
                className={buttonClass}
                onClick={rowsPage.goToPreviousPage}
                disabled={!rowsPage.hasPreviousPage}
            >
                Previous
            </button>
            <p className="text-sm text-muted">
                Showing {firstShown}–{lastShown} of {rowsPage.total}
            </p>
            <button
                type="button"
                className={buttonClass}
                onClick={rowsPage.goToNextPage}
                disabled={!rowsPage.hasNextPage}
            >
                Next
            </button>
        </div>
    );
}

export default PageButtons;
