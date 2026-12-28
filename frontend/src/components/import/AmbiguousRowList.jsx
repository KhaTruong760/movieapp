import { useState } from "react";
import { FiHelpCircle } from "react-icons/fi";
import { resolveImportRow } from "../../services/imports";
import useImportRows from "./useImportRows";
import PageButtons from "./PageButtons";

// The rows where several movies fit equally well. For each one the user
// picks the right movie from the candidates the worker saved.
//
// "onRowResolved" is called after a choice is saved, so the page can
// reload the progress (which also makes this list load again).
function AmbiguousRowList({ jobId, ambiguousCount, onRowResolved }) {
    const rowsPage = useImportRows(jobId, "ambiguous", ambiguousCount);

    if (ambiguousCount === 0) {
        return null;
    }

    return (
        <section className="mb-8">
            <h3 className="flex items-center gap-2 text-lg font-semibold mb-1">
                <FiHelpCircle className="text-accent" />
                Which movie did you mean?
            </h3>
            <p className="text-sm text-muted mb-4">
                These rows matched more than one movie. Pick the right one and it is added to your
                viewed list, with your rating.
            </p>

            {rowsPage.errorMessage && <p className="mb-4 text-sm text-danger">{rowsPage.errorMessage}</p>}

            <div className="bg-surface border border-border rounded-xl divide-y divide-border">
                {rowsPage.rows.map((row) => (
                    <AmbiguousRowCard key={row.row_no} jobId={jobId} row={row} onResolved={onRowResolved} />
                ))}
            </div>

            <PageButtons rowsPage={rowsPage} />
        </section>
    );
}

// One ambiguous row: what the file said, the candidates, and a confirm button.
function AmbiguousRowCard({ jobId, row, onResolved }) {
    // The tmdb_id of the candidate the user clicked, or null.
    const [chosenTmdbId, setChosenTmdbId] = useState(null);
    const [saving, setSaving] = useState(false);
    const [errorMessage, setErrorMessage] = useState("");

    const saveChoice = async () => {
        setSaving(true);
        setErrorMessage("");
        try {
            await resolveImportRow(jobId, row.row_no, chosenTmdbId);
            // Nothing else to do here: the list reloads without this row.
            await onResolved();
        } catch (error) {
            setErrorMessage(error.message);
            setSaving(false);
        }
    };

    let candidates = [];
    if (row.candidates) {
        candidates = row.candidates;
    }

    return (
        <div className="px-4 py-4">
            <p className="text-sm mb-3">
                <span className="text-muted">Row {row.row_no}: </span>
                <span className="font-semibold">{row.raw_title}</span>
                {row.raw_year && <span className="text-muted"> ({row.raw_year})</span>}
                {row.raw_rating && <span className="text-muted"> · your rating {row.raw_rating}/5</span>}
            </p>

            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                {candidates.map((candidate) => (
                    <CandidateButton
                        key={candidate.tmdb_id}
                        candidate={candidate}
                        isChosen={candidate.tmdb_id === chosenTmdbId}
                        disabled={saving}
                        onChoose={() => setChosenTmdbId(candidate.tmdb_id)}
                    />
                ))}
            </div>

            <div className="flex items-center gap-4 mt-3">
                <button
                    type="button"
                    onClick={saveChoice}
                    disabled={chosenTmdbId === null || saving}
                    className="bg-accent text-bg text-sm font-medium px-4 py-1.5 rounded-full hover:bg-accent-hover disabled:opacity-40 disabled:hover:bg-accent transition-colors"
                >
                    {saving ? "Saving..." : "Add to viewed"}
                </button>
                {errorMessage && <p className="text-sm text-danger">{errorMessage}</p>}
            </div>
        </div>
    );
}

// One movie the row might mean: poster, title and year.
function CandidateButton({ candidate, isChosen, disabled, onChoose }) {
    let poster = null;
    if (candidate.poster_path) {
        poster = `https://image.tmdb.org/t/p/w92${candidate.poster_path}`;
    }

    let buttonClass = "flex items-center gap-3 p-2 rounded-lg border text-left transition-colors";
    if (isChosen) {
        buttonClass += " border-accent bg-accent-soft";
    } else {
        buttonClass += " border-border hover:border-accent";
    }

    return (
        <button type="button" className={buttonClass} onClick={onChoose} disabled={disabled} aria-pressed={isChosen}>
            {poster ? (
                <img src={poster} alt="" className="w-10 h-14 object-cover rounded shrink-0" />
            ) : (
                <div className="w-10 h-14 rounded bg-surface-2 shrink-0" />
            )}
            <span className="min-w-0">
                <span className="block text-sm font-medium truncate">{candidate.title}</span>
                <span className="block text-xs text-muted">{candidate.year || "Unknown year"}</span>
            </span>
        </button>
    );
}

export default AmbiguousRowList;
