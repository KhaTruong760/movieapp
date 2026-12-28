import { useRef, useState } from "react";
import { FiUploadCloud } from "react-icons/fi";

// The box the user drops a CSV file on, or clicks to choose one.
// "onFileChosen" is called with the File object. While "uploading" is
// true the box is disabled, so the same file is not sent twice.
function FileDropZone({ onFileChosen, uploading }) {
    // True while a file is being dragged over the box, to highlight it.
    const [isDraggingOver, setIsDraggingOver] = useState(false);
    // The hidden <input type="file">. Clicking the box clicks this input.
    const fileInputRef = useRef(null);

    const openFilePicker = () => {
        if (uploading) {
            return;
        }
        fileInputRef.current.click();
    };

    const handleFileInputChange = (event) => {
        const chosenFile = event.target.files[0];
        if (chosenFile) {
            onFileChosen(chosenFile);
        }
        // Clear the input, so choosing the same file again still fires onChange.
        event.target.value = "";
    };

    const handleDragOver = (event) => {
        // Without preventDefault the browser would not allow a drop here.
        event.preventDefault();
        if (!uploading) {
            setIsDraggingOver(true);
        }
    };

    const handleDragLeave = () => {
        setIsDraggingOver(false);
    };

    const handleDrop = (event) => {
        // Without preventDefault the browser would open the file in the tab.
        event.preventDefault();
        setIsDraggingOver(false);
        if (uploading) {
            return;
        }
        const droppedFile = event.dataTransfer.files[0];
        if (droppedFile) {
            onFileChosen(droppedFile);
        }
    };

    // Pressing Enter or Space on the focused box opens the picker, like a button.
    const handleKeyDown = (event) => {
        if (event.key === "Enter" || event.key === " ") {
            event.preventDefault();
            openFilePicker();
        }
    };

    let boxClass = "flex flex-col items-center justify-center gap-3 text-center px-6 py-12 rounded-xl border-2 border-dashed transition-colors";
    if (uploading) {
        boxClass += " border-border bg-surface opacity-60 cursor-wait";
    } else if (isDraggingOver) {
        boxClass += " border-accent bg-accent-soft cursor-pointer";
    } else {
        boxClass += " border-border bg-surface hover:border-accent cursor-pointer";
    }

    return (
        <div
            role="button"
            tabIndex={0}
            aria-label="Choose a CSV file to import"
            aria-disabled={uploading}
            className={boxClass}
            onClick={openFilePicker}
            onKeyDown={handleKeyDown}
            onDragOver={handleDragOver}
            onDragLeave={handleDragLeave}
            onDrop={handleDrop}
        >
            <span className="w-14 h-14 rounded-full bg-accent-soft text-accent flex items-center justify-center">
                <FiUploadCloud size={28} />
            </span>

            {uploading ? (
                <p className="font-semibold">Uploading...</p>
            ) : (
                <p className="font-semibold">
                    Drop your CSV file here, or <span className="text-accent">choose a file</span>
                </p>
            )}

            <p className="text-sm text-muted max-w-md">
                Works with a Letterboxd export (ratings.csv, watched.csv or diary.csv), an IMDb
                ratings export, or any CSV with a <code>title</code> column and optional{" "}
                <code>year</code> and <code>rating</code> columns. Up to 5 MB.
            </p>

            <input
                ref={fileInputRef}
                type="file"
                accept=".csv,text/csv"
                className="hidden"
                onChange={handleFileInputChange}
            />
        </div>
    );
}

export default FileDropZone;
