import MovieCard from "../components/MovieCard"
import { useState, useEffect } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { searchMovies, getPopularMovies, getMoviesByGenre, GENRES, MORE_GENRES } from "../services/api";
import { authService } from '../services/auth';
import MovieBanner from "../components/Banner";


function Home() {
    const [searchParams] = useSearchParams();
    const [movies, setMovies] = useState([]);
    const [error, setError] = useState(null);
    const [loading, setLoading] = useState(true);
    const [user, setUser] = useState(null);
    const [currentPage, setCurrentPage] = useState(1);
    const navigate = useNavigate()

    // The search box in the top bar and the genre links in the sidebar
    // both put their value in the URL, so we read them from there
    const searchQuery = searchParams.get("q") || "";
    const genreId = searchParams.get("genre") || "";
    const genre = [...GENRES, ...MORE_GENRES].find((g) => String(g.id) === genreId);

    const nextPage = () => {
        setCurrentPage((currentPage) => currentPage + 1);
    }

    const prevPage = () => {
        setCurrentPage((currentPage) => Math.max(currentPage - 1, 1));
    }

    useEffect(() => {
        const checkAuth = async () => {
            try {
                const currentUser = await authService.checkAuthStatus();
                // Browsing movies works without an account, so just skip setting the user
                if (!currentUser) {
                    return;
                }
                setUser(currentUser);
            } catch (err) {
                console.error("Authentication error:", err);
                navigate('/login');
            }
        };

        checkAuth();
    }, [navigate]);

    // Go back to page 1 whenever the search or genre changes
    useEffect(() => {
        setCurrentPage(1);
    }, [searchQuery, genreId]);

    useEffect(() => {
        const loadData = async () => {
            try {
                setLoading(true);
                let movieResults;

                if (searchQuery.trim()) {
                    movieResults = await searchMovies(searchQuery, currentPage);
                } else if (genreId) {
                    movieResults = await getMoviesByGenre(genreId, currentPage);
                } else {
                    movieResults = await getPopularMovies(currentPage);
                }

                setMovies(movieResults);
                setError(null);
            } catch (err) {
                console.log(err);
                setError("Failed to load movies...");

                if (err.response && err.response.status === 401) {
                    navigate('/login');
                }
            } finally {
                setLoading(false);
            }
        };

        loadData();
    }, [currentPage, searchQuery, genreId, user, navigate]);

    // Pick the heading that matches what we are showing
    let heading = "Trending Movies";
    if (searchQuery.trim()) {
        heading = `Results for "${searchQuery}"`;
    } else if (genre) {
        heading = `${genre.name} Movies`;
    }

    // The big banner only makes sense on the plain home page
    const showBanner = !searchQuery.trim() && !genreId;


return (
    <div className="px-4 md:px-8 py-6">
        {showBanner && <MovieBanner />}

        <div className="flex items-center justify-between mt-8 mb-5">
            <h2 className="text-xl font-bold">{heading}</h2>
            <span className="text-muted text-sm">Page {currentPage}</span>
        </div>

        {error && (
            <div className="text-center text-danger bg-danger/10 border border-danger/30 p-4 rounded-lg mb-8">
                {error}
            </div>
        )}

        {loading ? (
            <div className="flex justify-center items-center h-64">
                <div className="animate-spin rounded-full h-12 w-12 border-t-2 border-accent"></div>
            </div>
        ) : (
            <div>
                {movies.length === 0 && (
                    <p className="text-muted text-center py-16">No movies found.</p>
                )}
                <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5 2xl:grid-cols-6 gap-5">
                    {movies.map((movie) => (
                        <MovieCard movie={movie} key={movie.id} />
                    ))}
                </div>
                <div className="flex justify-center items-center gap-4 mt-10">
                    {currentPage > 1 && (
                        <button
                            onClick={prevPage}
                            className="px-4 py-2 bg-surface border border-border rounded-lg hover:bg-surface-2 transition-colors"
                        >
                            Previous
                        </button>
                    )}
                    <span className="text-muted text-sm">
                        Page {currentPage}
                    </span>
                    <button
                        onClick={nextPage}
                        className="px-4 py-2 bg-surface border border-border rounded-lg hover:bg-surface-2 transition-colors"
                    >
                        Next
                    </button>
                </div>
            </div>
        )}
    </div>
);
};
export default Home;
