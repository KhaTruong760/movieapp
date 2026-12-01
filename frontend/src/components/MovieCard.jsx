import "../css/MovieCard.css"
import { useMovieContext } from "../context/MovieContext"
import axios from "axios"
import { useState, useEffect, useRef } from "react"
import { FiMoreHorizontal, FiStar } from "react-icons/fi"
import MovieDetailModal from "./MovieDetailModal"
import { API_URL } from "../services/api"

// A poster card with a "..." menu in the corner and the title + rating below.
// extraMenuItems lets a page add its own actions to the menu,
// for example "Remove from watchlist". Each item is { label, onClick }.
function MovieCard({ movie, extraMenuItems = [] }) {
    const { isFavorite, addToFavorites, removeFromFavorites } = useMovieContext()
    const favorite = isFavorite(movie.id)
    const [imgLoaded, setImgLoaded] = useState(false)
    const [imgError, setImgError] = useState(false)
    const [modalOpen, setModalOpen] = useState(false)
    const [menuOpen, setMenuOpen] = useState(false)
    const menuRef = useRef(null)

    const movieId = movie.id || movie.movie_id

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
        if (favorite) removeFromFavorites(movie.id)
        else addToFavorites(movie)
    }

    const addToWatchlist = async () => {
        try {
            await axios.post(`${API_URL}/api/v1/watchlist/add`, { id: movieId })
        } catch (e) { /* toast later */ }
    }

    const addToViewed = async () => {
        try {
            await axios.post(`${API_URL}/api/v1/viewed/add`, { id: movieId })
        } catch (e) { /* toast later */ }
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
        { label: "Add to watchlist", onClick: addToWatchlist },
        { label: "Mark as viewed", onClick: addToViewed },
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
                    <p className="flex items-center gap-1 text-xs text-muted mt-1.5">
                        {rating ? (
                            <>
                                <FiStar className="text-accent fill-accent" size={12} />
                                <span className="text-text font-medium">{rating}</span>
                            </>
                        ) : (
                            year
                        )}
                    </p>
                </div>
            </div>

            {modalOpen && (
                <MovieDetailModal movie={movie} onClose={() => setModalOpen(false)} />
            )}
        </>
    )
}

export default MovieCard
