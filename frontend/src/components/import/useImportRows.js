import { useEffect, useState } from "react";
import { getImportRows } from "../../services/imports";

// How many rows one page of a list shows.
export const ROWS_PAGE_SIZE = 20;

// Loads one page of an import's rows with the given status, for example
// every "ambiguous" row.
//
// "rowCount" is how many rows have that status according to the progress
// endpoint. Whenever it changes (the worker found more, or the user
// resolved one) the page is loaded again, so the list stays up to date
// without polling the rows separately.
function useImportRows(jobId, status, rowCount) {
    // How many rows to skip: 0 for the first page, ROWS_PAGE_SIZE for the second...
    const [offset, setOffset] = useState(0);
    const [rows, setRows] = useState([]);
    const [total, setTotal] = useState(0);
    const [errorMessage, setErrorMessage] = useState("");

    useEffect(() => {
        // Set to true when this effect is replaced by a newer one, so an
        // older, slower answer cannot overwrite a newer one.
        let isOutdated = false;

        const loadRows = async () => {
            if (rowCount === 0) {
                setRows([]);
                setTotal(0);
                return;
            }
            try {
                const page = await getImportRows(jobId, status, ROWS_PAGE_SIZE, offset);
                if (isOutdated) {
                    return;
                }
                // The last row on a later page was resolved: go back one page.
                if (page.rows.length === 0 && offset > 0) {
                    setOffset(offset - ROWS_PAGE_SIZE);
                    return;
                }
                setRows(page.rows);
                setTotal(page.total);
                setErrorMessage("");
            } catch (error) {
                if (!isOutdated) {
                    setErrorMessage(error.message);
                }
            }
        };

        loadRows();

        return () => {
            isOutdated = true;
        };
    }, [jobId, status, rowCount, offset]);

    const hasPreviousPage = offset > 0;
    const hasNextPage = offset + ROWS_PAGE_SIZE < total;

    const goToPreviousPage = () => {
        setOffset(offset - ROWS_PAGE_SIZE);
    };

    const goToNextPage = () => {
        setOffset(offset + ROWS_PAGE_SIZE);
    };

    return {
        rows,
        total,
        offset,
        errorMessage,
        hasPreviousPage,
        hasNextPage,
        goToPreviousPage,
        goToNextPage,
    };
}

export default useImportRows;
