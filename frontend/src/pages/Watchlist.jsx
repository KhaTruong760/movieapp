import "../css/Watchlist.css"
import { useState, useEffect } from "react"
import { FiBookmark } from "react-icons/fi"
import MovieCard from "../components/MovieCard"
import PageHeader from "../components/PageHeader"
import SortSelect from "../components/SortSelect"
import EmptyState from "../components/EmptyState"
import axios from "axios"
import { API_URL } from "../services/api"

const sortOptions = [
    { value: "recent", label: "Recently Added" },
    { value: "title", label: "Title A-Z" },
    { value: "release", label: "Release Date" },
]

// Returns a sorted copy of the list without changing the original
const sortMovies = (movies, sortBy) => {
    const sorted = [...movies]
    if (sortBy === "title") {
        sorted.sort((a, b) => a.title.localeCompare(b.title))
    } else if (sortBy === "release") {
        sorted.sort((a, b) => (b.release_date || "").localeCompare(a.release_date || ""))
    } else {
        // The server returns oldest first, so flip it to show the newest first
        sorted.reverse()
    }
    return sorted
}

function Watchlist() {
    const [watchlist, setWatchlist] = useState([])
    const [sortBy, setSortBy] = useState("recent")
    const [message, setMessage] = useState('')
    useEffect(() => {
        const fetchWatchlist = async () => {
            try {
                const response = await axios.get(`${API_URL}/api/v1/watchlist`);
                setWatchlist(response.data);
            }
                catch (error) {
                    setMessage('Error getting watchlist');
                }
            };
            fetchWatchlist();
        }, []);
        const removeFromWatchlist = async (movie_id) => {
            try {
                await axios.post(`${API_URL}/api/v1/watchlist/remove`, { id : movie_id  });
                setWatchlist(watchlist.filter((movie) => movie.movie_id !== movie_id))
                setMessage('Removed from watchlist!');
            } catch (error) {
                setMessage(error.response?.data?.error || 'Error removing from watchlist');
            }
            setTimeout(() => setMessage(''), 3000);
        };


        return (
            <div className="px-4 md:px-8 py-8">
                <PageHeader icon={FiBookmark} title="My Watchlist" subtitle="Movies you want to watch later.">
                    <SortSelect value={sortBy} onChange={setSortBy} options={sortOptions} />
                </PageHeader>
                {message && <p className="mb-4 text-sm text-accent">{message}</p>}
                {watchlist.length === 0 ? (
                    <EmptyState
                        title="Your watchlist is empty"
                        text="Movies you save to watch later will show up here."
                    />
                ) : (
                    <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5 gap-5">
                        {sortMovies(watchlist, sortBy).map((movie) => (
                            <MovieCard
                                key={movie.movie_id}
                                movie={movie}
                                extraMenuItems={[
                                    { label: "Remove from watchlist", onClick: () => removeFromWatchlist(movie.movie_id) },
                                ]}
                            />
                        ))}
                    </div>
                )}
            </div>
        );
    };


export default Watchlist
