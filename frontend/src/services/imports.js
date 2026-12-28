// Calls to the watch-history import endpoints (backend/app/routers/imports.py).
//
// Every function throws an Error whose message is the backend's own error
// text (for example "The file is too large. The limit is 5 MB."), so the
// page can show it to the user as it is.
import axios from "axios";
import { API_URL } from "./api";

const IMPORTS_URL = `${API_URL}/api/v1/imports`;

// The backend answers errors with {"error": "..."}. Turn that into an Error.
const toReadableError = (error, fallbackMessage) => {
    const backendMessage = error.response?.data?.error;
    const readableError = new Error(backendMessage || fallbackMessage);
    // Kept so the page can react to a specific status, like 404.
    readableError.status = error.response?.status;
    return readableError;
};

// Upload a CSV file. Returns {job_id, status, total_rows, processed_rows, duplicate, ...}.
// "duplicate" is true when this exact file was uploaded before: the
// backend then returns the existing job instead of importing it again.
export const uploadImportFile = async (file) => {
    const formData = new FormData();
    formData.append("file", file);

    try {
        const response = await axios.post(IMPORTS_URL, formData, { withCredentials: true });
        return response.data;
    } catch (error) {
        throw toReadableError(error, "The file could not be uploaded.");
    }
};

// The user's newest import, or null if they have never imported anything.
// It has the same fields as getImportProgress returns.
export const getLatestImport = async () => {
    try {
        const response = await axios.get(IMPORTS_URL, {
            params: { limit: 1 },
            withCredentials: true,
        });
        const imports = response.data.imports;
        if (imports.length === 0) {
            return null;
        }
        return imports[0];
    } catch (error) {
        throw toReadableError(error, "Could not load your imports.");
    }
};

// Progress of one job: status, processed_rows, total_rows, row_counts, error_message.
export const getImportProgress = async (jobId) => {
    try {
        const response = await axios.get(`${IMPORTS_URL}/${jobId}`, { withCredentials: true });
        return response.data;
    } catch (error) {
        throw toReadableError(error, "Could not load the import progress.");
    }
};

// One page of a job's rows with the given status.
// Returns {total, limit, offset, rows}.
export const getImportRows = async (jobId, status, limit, offset) => {
    try {
        const response = await axios.get(`${IMPORTS_URL}/${jobId}/rows`, {
            params: { status: status, limit: limit, offset: offset },
            withCredentials: true,
        });
        return response.data;
    } catch (error) {
        throw toReadableError(error, "Could not load the rows of this import.");
    }
};

// Tell the backend which movie a row means. The movie is then added to the
// user's viewed list (and rated, if the row had a rating).
export const resolveImportRow = async (jobId, rowNo, tmdbId) => {
    try {
        const response = await axios.post(
            `${IMPORTS_URL}/${jobId}/rows/${rowNo}/resolve`,
            { tmdb_id: tmdbId },
            { withCredentials: true }
        );
        return response.data;
    } catch (error) {
        throw toReadableError(error, "Could not save your choice.");
    }
};
