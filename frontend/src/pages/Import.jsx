import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { FiUpload } from "react-icons/fi";
import PageHeader from "../components/PageHeader";
import EmptyState from "../components/EmptyState";
import FileDropZone from "../components/import/FileDropZone";
import ImportProgress from "../components/import/ImportProgress";
import AmbiguousRowList from "../components/import/AmbiguousRowList";
import FailedRowList from "../components/import/FailedRowList";
import { authService } from "../services/auth";
import { getImportProgress, getLatestImport, uploadImportFile } from "../services/imports";
import { useMovieContext } from "../context/MovieContext";

// How often to ask the backend for progress while a job is running.
const POLL_EVERY_MILLISECONDS = 2000;

const isFinishedStatus = (status) => {
    return status === "completed" || status === "failed";
};

// When the page opens, the latest import is shown again only if the user
// still has a reason to look at it: it is still running, or some rows are
// waiting for the user to pick a movie. Otherwise the upload box is shown.
const latestImportNeedsAttention = (latestImport) => {
    if (!isFinishedStatus(latestImport.status)) {
        return true;
    }
    if (latestImport.row_counts.ambiguous > 0) {
        return true;
    }
    return false;
};

function Import() {
    const { loadViewed } = useMovieContext();
    const username = authService.getName();

    // The job being shown, or null to show the upload box.
    const [jobId, setJobId] = useState(null);
    // True while the page asks the backend for the user's latest import.
    // Signed-out users have nothing to look up.
    const [lookingForLatestImport, setLookingForLatestImport] = useState(Boolean(username));
    // The latest answer from GET /imports/{jobId}, or null before the first one.
    const [progress, setProgress] = useState(null);
    const [uploading, setUploading] = useState(false);
    const [errorMessage, setErrorMessage] = useState("");
    const [infoMessage, setInfoMessage] = useState("");

    const showJob = (newJobId) => {
        setJobId(newJobId);
    };

    const showUploadBox = () => {
        setJobId(null);
        setProgress(null);
    };

    // Once, when the page opens: show the latest import again if it still
    // needs the user (see latestImportNeedsAttention).
    useEffect(() => {
        if (!username) {
            return;
        }

        // Set when the user leaves the page before the answer arrives.
        let stopped = false;

        const findLatestImport = async () => {
            try {
                const latestImport = await getLatestImport();
                if (stopped) {
                    return;
                }
                if (latestImport && latestImportNeedsAttention(latestImport)) {
                    // The answer already holds the progress, so the page can
                    // show it right away instead of waiting for the first poll.
                    setProgress(latestImport);
                    showJob(latestImport.job_id);
                }
            } catch (error) {
                if (!stopped) {
                    // The upload box is still shown, so the user can go on.
                    setErrorMessage(error.message);
                }
            } finally {
                if (!stopped) {
                    setLookingForLatestImport(false);
                }
            }
        };

        findLatestImport();

        return () => {
            stopped = true;
        };
    }, [username]);

    // Poll the progress every 2 seconds until the job is finished.
    // A new setTimeout is only started after the previous answer arrived,
    // so a slow backend never gets several requests piling up.
    useEffect(() => {
        if (!jobId) {
            return;
        }

        let stopped = false;
        let timeoutId = null;

        const checkProgress = async () => {
            try {
                const latestProgress = await getImportProgress(jobId);
                if (stopped) {
                    return;
                }
                setProgress(latestProgress);
                setErrorMessage("");

                if (isFinishedStatus(latestProgress.status)) {
                    // The import added movies, so refresh the saved lists
                    // that other pages use (for example the "viewed" icons).
                    loadViewed();
                    return;
                }
            } catch (error) {
                if (stopped) {
                    return;
                }
                if (error.status === 404) {
                    // The job is gone. Start over.
                    showUploadBox();
                    return;
                }
                // Probably a short network problem: show it, and keep trying.
                setErrorMessage(error.message);
            }
            timeoutId = setTimeout(checkProgress, POLL_EVERY_MILLISECONDS);
        };

        checkProgress();

        // Runs when the user leaves the page or the job changes.
        return () => {
            stopped = true;
            clearTimeout(timeoutId);
        };
        // showUploadBox and loadViewed are left out on purpose: they are new
        // functions on every render, and listing them would restart the
        // polling every time the page re-renders.
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [jobId]);

    const handleFileChosen = async (file) => {
        setErrorMessage("");
        setInfoMessage("");

        if (!file.name.toLowerCase().endsWith(".csv")) {
            setErrorMessage("Please choose a .csv file.");
            return;
        }

        setUploading(true);
        try {
            const uploadResult = await uploadImportFile(file);
            if (uploadResult.duplicate) {
                setInfoMessage("You uploaded this file before, so here is that import again. Nothing was imported twice.");
            }
            setProgress(null);
            showJob(uploadResult.job_id);
        } catch (error) {
            setErrorMessage(error.message);
        } finally {
            setUploading(false);
        }
    };

    // Called after the user picks a movie for an ambiguous row.
    const handleRowResolved = async () => {
        try {
            const latestProgress = await getImportProgress(jobId);
            setProgress(latestProgress);
        } catch (error) {
            setErrorMessage(error.message);
        }
        loadViewed();
    };

    const handleStartNewImport = () => {
        setInfoMessage("");
        setErrorMessage("");
        showUploadBox();
    };

    if (!username) {
        return (
            <div className="px-4 md:px-8 py-8">
                <PageHeader icon={FiUpload} title="Import History" subtitle="Bring your watch history from Letterboxd or IMDb." />
                <EmptyState title="Sign in to import" text="Your imported movies are added to your own viewed list, so you need to be signed in." />
                <p className="text-center mt-4">
                    <Link to="/login" className="text-accent hover:underline">Go to sign in</Link>
                </p>
            </div>
        );
    }

    return (
        <div className="px-4 md:px-8 py-8 max-w-5xl">
            <PageHeader icon={FiUpload} title="Import History" subtitle="Bring your watch history from Letterboxd or IMDb." />

            {errorMessage && <p className="mb-4 text-sm text-danger">{errorMessage}</p>}
            {infoMessage && <p className="mb-4 text-sm text-accent">{infoMessage}</p>}

            {lookingForLatestImport && (
                <div className="flex justify-center items-center h-40">
                    <div className="animate-spin rounded-full h-10 w-10 border-t-2 border-accent"></div>
                </div>
            )}

            {!lookingForLatestImport && !jobId && (
                <FileDropZone onFileChosen={handleFileChosen} uploading={uploading} />
            )}

            {jobId && !progress && (
                <div className="flex justify-center items-center h-40">
                    <div className="animate-spin rounded-full h-10 w-10 border-t-2 border-accent"></div>
                </div>
            )}

            {jobId && progress && (
                <>
                    <ImportProgress progress={progress} onStartNewImport={handleStartNewImport} />
                    <AmbiguousRowList
                        jobId={jobId}
                        ambiguousCount={progress.row_counts.ambiguous}
                        onRowResolved={handleRowResolved}
                    />
                    <FailedRowList jobId={jobId} failedCount={progress.row_counts.failed} />
                </>
            )}
        </div>
    );
}

export default Import;
