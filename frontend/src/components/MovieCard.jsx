import "../css/MovieCard.css"
import { useMovieContext } from "../context/MovieContext"
import { useState, useEffect, useRef } from "react"
import { FiMoreHorizontal, FiStar, FiEye, FiHeart, FiPlus, FiCheck } from "react-icons/fi"
import MovieDetailModal from "./MovieDetailModal"

// A poster card with a "..." menu in the corner and the title + rating below.
// extraMenuItems lets a page add its own actions to the menu,
// for example "Remove from watchlist". Each item is { label, onClick }.
function MovieCard({ movie, extraMenuItems = [] }) {
    const {
        isFavorite,
        addToFavorites,
        removeFromFavorites,
        isInWatchlist,
        addToWatchlist,
        removeFromWatchlist,
        isViewed,
        addToViewed,
        removeFromViewed,
    } = useMovieContext()
    const [imgLoaded, setImgLoaded] = useState(false)
    const [imgError, setImgError] = useState(false)
    const [modalOpen, setModalOpen] = useState(false)
    const [menuOpen, setMenuOpen] = useState(false)
    const menuRef = useRef(null)

    const movieId = movie.id || movie.movie_id
    const favorite = isFavorite(movieId)
    const inWatchlist = isInWatchlist(movieId)
    const viewed = isViewed(movieId)

    // Close the "..." menu when clicking anywhere else on the page
    useEffect(() => {
        const handleClickOutside = (event) => {
            if (menuRef.current && !menuRef.current.contains(event.target)) {
                setMenuOpen(false)
            }
        }

        document.addEventListener("mousedown", handleClickOutside)
        return () => {
            document.removeEventListener("mousedown", handleClickOutside)
        }
    }, [])

    const stopAnd = (fn) => (e) => {
        e.preventDefault()
        e.stopPropagation()
        fn()
        setMenuOpen(false)
    }

    const toggleFavorite = () => {
        if (favorite) removeFromFavorites(movieId)
        else addToFavorites(movie)
    }

    const toggleWatchlist = () => {
        if (inWatchlist) removeFromWatchlist(movieId)
        else addToWatchlist(movieId)
    }

    const toggleViewed = () => {
        if (viewed) removeFromViewed(movieId)
        else addToViewed(movieId)
    }

    // The status buttons sit inside the card, so stop their clicks
    // and key presses from reaching the card and opening the modal
    const handleStatusClick = (toggleFunction) => (event) => {
        event.preventDefault()
        event.stopPropagation()
        toggleFunction()
    }

    const stopKeyFromReachingCard = (event) => {
        event.stopPropagation()
    }


    // Movies from our backend have poster_path, recommendations have a full poster URL
    const poster = movie.poster
        ? movie.poster
        : movie.poster_path
        ? `https://image.tmdb.org/t/p/w500${movie.poster_path}`
        : null

    const year = movie.release_date?.split("-")[0]

    // TMDB ratings are out of 10, show one decimal like "8.1"
    const rating = movie.vote_average ? movie.vote_average.toFixed(1) : null

    const openModal = () => setModalOpen(true)
    const onCardKey = (e) => {
        if (e.key === "Enter" || e.key === " ") {
            e.preventDefault()
            openModal()
        }
    }

    const menuItems = [
        { label: favorite ? "Remove from favorites" : "Add to favorites", onClick: toggleFavorite },
        { label: "Add to watchlist", onClick: () => addToWatchlist(movieId) },
        { label: "Mark as viewed", onClick: () => addToViewed(movieId) },
        ...extraMenuItems,
    ]

    return (
        <>
            <div
                role="button"
                tabIndex={0}
                onClick={openModal}
                onKeyDown={onCardKey}
                className="movie-card group relative flex flex-col w-full text-left rounded-xl overflow-hidden border border-border bg-surface-2 cursor-pointer"
                aria-label={`Open details for ${movie.title}`}
            >
                <div className="relative aspect-[2/3] w-full bg-surface">
                    {!imgLoaded && !imgError && (
                        <div className="skeleton absolute inset-0" />
                    )}
                    {poster && !imgError ? (
                        <img
                            src={poster}
                            alt={movie.title}
                            onLoad={() => setImgLoaded(true)}
                            onError={() => setImgError(true)}
                            className={`w-full h-full object-cover transition-opacity duration-300 ${
                                imgLoaded ? "opacity-100" : "opacity-0"
                            }`}
                        />
                    ) : imgError ? (
                        <div className="w-full h-full flex items-center justify-center text-muted text-xs px-4 text-center">
                            No poster
                        </div>
                    ) : null}

                    {/* The "..." button and its dropdown menu */}
                    <div className="absolute top-2 right-2" ref={menuRef}>
                        <button
                            type="button"
                            aria-label="More actions"
                            onClick={(e) => {
                                e.stopPropagation()
                                setMenuOpen(!menuOpen)
                            }}
                            className="w-8 h-8 rounded-lg bg-black/60 text-white flex items-center justify-center hover:bg-black/85 transition-colors"
                        >
                            <FiMoreHorizontal size={16} />
                        </button>
                        {menuOpen && (
                            <div className="absolute right-0 mt-1 w-48 bg-surface-2 border border-border rounded-lg shadow-xl py-1 overflow-hidden z-10">
                                {menuItems.map((item) => (
                                    <button
                                        key={item.label}
                                        type="button"
                                        onClick={stopAnd(item.onClick)}
                                        className="w-full text-left px-3 py-2 text-sm text-text hover:bg-surface transition-colors"
                                    >
                                        {item.label}
                                    </button>
                                ))}
                            </div>
                        )}
                    </div>
                </div>

                <div className="p-3">
                    <h3 className="font-semibold text-sm leading-snug line-clamp-2">
                        {movie.title}
                    </h3>
                    <div className="flex items-center justify-between mt-1.5">
                        <p className="flex items-center gap-1 text-xs text-muted">
                            {rating ? (
                                <>
                                    <FiStar className="text-accent fill-accent" size={12} />
                                    <span className="text-text font-medium">{rating}</span>
                                </>
                            ) : (
                                year
                            )}
                        </p>

                        {/* Status buttons: gray when not saved, colored when saved. Click to toggle. */}
                        <div className="flex items-center gap-0.5">
                            <button
                                type="button"
                                title={viewed ? "Remove from viewed" : "Mark as viewed"}
                                aria-label={viewed ? "Remove from viewed" : "Mark as viewed"}
                                aria-pressed={viewed}
                                onClick={handleStatusClick(toggleViewed)}
                                onKeyDown={stopKeyFromReachingCard}
                                className={`w-7 h-7 rounded-full flex items-center justify-center bg-surface/50 hover:bg-surface transition-colors ${
                                    viewed ? "text-accent" : "text-gray-400 hover:text-text"
                                }`}
                            >
                                <FiEye size={15} />
                            </button>
                            <button
                                type="button"
                                title={inWatchlist ? "Remove from watchlist" : "Add to watchlist"}
                                aria-label={inWatchlist ? "Remove from watchlist" : "Add to watchlist"}
                                aria-pressed={inWatchlist}
                                onClick={handleStatusClick(toggleWatchlist)}
                                onKeyDown={stopKeyFromReachingCard}
                                className={`w-7 h-7 rounded-full flex items-center justify-center bg-surface/50 hover:bg-surface transition-colors ${
                                    inWatchlist ? "text-accent" : "text-gray-400 hover:text-text"
                                }`}
                            >
                                {inWatchlist ? <FiCheck size={15} /> : <FiPlus size={15} />}
                            </button>
                            <button
                                type="button"
                                title={favorite ? "Remove from favorites" : "Add to favorites"}
                                aria-label={favorite ? "Remove from favorites" : "Add to favorites"}
                                aria-pressed={favorite}
                                onClick={handleStatusClick(toggleFavorite)}
                                onKeyDown={stopKeyFromReachingCard}
                                className={`w-7 h-7 rounded-full flex items-center justify-center bg-surface/50 hover:bg-surface transition-colors ${
                                    favorite ? "text-danger" : "text-gray-400 hover:text-text"
                                }`}
                            >
                                <FiHeart size={15} className={favorite ? "fill-current" : ""} />
                            </button>
                        </div>
                    </div>
                </div>
            </div>

            {modalOpen && (
                <MovieDetailModal movie={movie} onClose={() => setModalOpen(false)} />
            )}
        </>
    )
}

export default MovieCard
