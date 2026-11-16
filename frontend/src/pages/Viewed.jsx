import {useState, useEffect, useRef} from "react";
import { FiCheckCircle, FiPlayCircle, FiStar, FiBarChart2, FiMoreHorizontal } from "react-icons/fi";
import axios from "axios";
import StarRating from "../components/Rating";
import MovieDetailModal from "../components/MovieDetailModal";
import PageHeader from "../components/PageHeader";
import SortSelect from "../components/SortSelect";
import EmptyState from "../components/EmptyState";
import { API_URL } from "../services/api";

const sortOptions = [
    { value: "recent", label: "Recently Viewed" },
    { value: "title", label: "Title A-Z" },
    { value: "rating", label: "Highest Rated" },
];

// Returns a sorted copy of the list without changing the original
const sortMovies = (movies, sortBy, ratings) => {
    const sorted = [...movies];
    if (sortBy === "title") {
        sorted.sort((a, b) => a.title.localeCompare(b.title));
    } else if (sortBy === "rating") {
        sorted.sort((a, b) => (ratings[b.movie_id] || 0) - (ratings[a.movie_id] || 0));
    } else {
        // The server returns oldest first, so flip it to show the newest first
        sorted.reverse();
    }
    return sorted;
};


function Viewed() {
    const [viewed, setViewed] = useState([]);
    // The user's star rating for each movie, keyed by movie id
    const [ratings, setRatings] = useState({});
    const [loading, setLoading] = useState(true);
    const [sortBy, setSortBy] = useState("recent");
    const [message, setMessage] = useState('')
    useEffect(() => {
        const fetchViewed = async () => {
            try {
                 const response = await axios.get(`${API_URL}/api/viewed`);
                setViewed(response.data);

                // Ask the backend for the user's rating of every viewed movie
                const ratingResponses = await Promise.all(
                    response.data.map((movie) => axios.get(`${API_URL}/api/rating/${movie.movie_id}`))
                );
                const loadedRatings = {};
                ratingResponses.forEach((ratingResponse) => {
                    const { movieID, userRating } = ratingResponse.data;
                    if (userRating) loadedRatings[movieID] = userRating;
                });
                setRatings(loadedRatings);
            } catch (error) {
                setMessage('Error getting viewed list');
            } finally {
                setLoading(false);
            }
        };
        fetchViewed();
    }, []);
    const removeFromViewed = async (movie_id) => {
        try {
            await axios.post(`${API_URL}/api/viewed/remove`, {id : movie_id});
            setViewed(viewed.filter((movie) => movie.movie_id !== movie_id))
            setMessage('Removed from Viewed!');
        } catch (error) {
            setMessage(error.response?.data?.error || 'Error removing from Viewed');
        }
        setTimeout(() => setMessage(''), 3000);
    };

    // Called by the star rating component so the stats stay up to date
    const handleRated = (movie_id, newRating) => {
        setRatings({ ...ratings, [movie_id]: newRating });
    };

    // Numbers for the three stat cards
    const ratedValues = Object.values(ratings);
    const averageRating = ratedValues.length > 0
        ? (ratedValues.reduce((sum, rating) => sum + rating, 0) / ratedValues.length).toFixed(1)
        : "-";
    const decades = new Set(
        viewed
            .filter((movie) => movie.release_date)
            .map((movie) => movie.release_date.slice(0, 3) + "0s")
    );


return (
    <div className="px-4 md:px-8 py-8">
        <PageHeader icon={FiCheckCircle} title="Viewed Movies" subtitle="Movies you've watched.">
            <SortSelect value={sortBy} onChange={setSortBy} options={sortOptions} />
        </PageHeader>
        {message && <p className="mb-4 text-sm text-accent">{message}</p>}

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 mb-8">
            <StatCard icon={FiPlayCircle} value={viewed.length} label="Movies Viewed" />
            <StatCard icon={FiStar} value={averageRating} label="Avg. Rating" />
            <StatCard icon={FiBarChart2} value={decades.size} label="Decades Explored" />
        </div>

        {loading ? (
            <div className="flex justify-center items-center h-40">
                <div className="animate-spin rounded-full h-10 w-10 border-t-2 border-accent"></div>
            </div>
        ) : viewed.length === 0 ? (
            <EmptyState
                title="Nothing viewed yet"
                text="Movies you mark as viewed will show up here."
            />
        ) : (
            <div className="bg-surface border border-border rounded-xl divide-y divide-border">
                {sortMovies(viewed, sortBy, ratings).map((movie) => (
                    <ViewedRow
                        key={movie.movie_id}
                        movie={movie}
                        rating={ratings[movie.movie_id]}
                        onRated={(newRating) => handleRated(movie.movie_id, newRating)}
                        onRemove={() => removeFromViewed(movie.movie_id)}
                    />
                ))}
            </div>
        )}
    </div>
);
};

// One of the three boxes above the list
function StatCard({ icon, value, label }) {
    const Icon = icon;

    return (
        <div className="flex items-center gap-4 bg-surface border border-border rounded-xl px-5 py-4">
            <span className="w-11 h-11 rounded-lg bg-accent-soft text-accent flex items-center justify-center">
                <Icon size={22} />
            </span>
            <div>
                <p className="text-2xl font-bold leading-tight">{value}</p>
                <p className="text-sm text-muted">{label}</p>
            </div>
        </div>
    );
}

// One line in the viewed list: poster, title, year, stars and a "..." menu
function ViewedRow({ movie, rating, onRated, onRemove }) {
    const [menuOpen, setMenuOpen] = useState(false);
    const [modalOpen, setModalOpen] = useState(false);
    const menuRef = useRef(null);

    // Close the "..." menu when clicking anywhere else on the page
    useEffect(() => {
        const handleClickOutside = (event) => {
            if (menuRef.current && !menuRef.current.contains(event.target)) {
                setMenuOpen(false);
            }
        };

        document.addEventListener("mousedown", handleClickOutside);
        return () => {
            document.removeEventListener("mousedown", handleClickOutside);
        };
    }, []);

    const poster = movie.poster_path
        ? `https://image.tmdb.org/t/p/w200${movie.poster_path}`
        : null;
    const year = movie.release_date?.split("-")[0];

    return (
        <div className="flex items-center gap-4 px-4 py-3">
            <button type="button" onClick={() => setModalOpen(true)} className="shrink-0">
                {poster ? (
                    <img src={poster} alt={movie.title} className="w-20 h-12 object-cover rounded-md" />
                ) : (
                    <div className="w-20 h-12 rounded-md bg-surface-2" />
                )}
            </button>

            <div className="flex-1 min-w-0">
                <button
                    type="button"
                    onClick={() => setModalOpen(true)}
                    className="font-semibold text-sm hover:text-accent transition-colors truncate block max-w-full text-left"
                >
                    {movie.title}
                </button>
                <p className="text-xs text-muted mt-0.5 truncate">
                    {year && <span>{year}</span>}
                    {year && movie.overview && <span> · </span>}
                    {movie.overview}
                </p>
            </div>

            <div className="hidden sm:flex items-center gap-2 text-sm">
                <StarRating movieID={movie.movie_id} initialRating={rating || null} onRated={onRated} />
                <span className="text-muted w-14">{rating ? `${rating}/5` : "Not rated"}</span>
            </div>

            <div className="relative" ref={menuRef}>
                <button
                    type="button"
                    aria-label="More actions"
                    onClick={() => setMenuOpen(!menuOpen)}
                    className="w-8 h-8 rounded-lg text-muted flex items-center justify-center hover:bg-surface-2 hover:text-text transition-colors"
                >
                    <FiMoreHorizontal size={16} />
                </button>
                {menuOpen && (
                    <div className="absolute right-0 mt-1 w-44 bg-surface-2 border border-border rounded-lg shadow-xl py-1 overflow-hidden z-10">
                        <button
                            type="button"
                            onClick={() => { setMenuOpen(false); setModalOpen(true); }}
                            className="w-full text-left px-3 py-2 text-sm text-text hover:bg-surface transition-colors"
                        >
                            See details
                        </button>
                        <button
                            type="button"
                            onClick={() => { setMenuOpen(false); onRemove(); }}
                            className="w-full text-left px-3 py-2 text-sm text-danger hover:bg-surface transition-colors"
                        >
                            Remove from viewed
                        </button>
                    </div>
                )}
            </div>

            {modalOpen && (
                <MovieDetailModal movie={movie} onClose={() => setModalOpen(false)} />
            )}
        </div>
    );
}


export default Viewed
