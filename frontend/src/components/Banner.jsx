import { useState, useEffect } from "react";
import axios from "axios";
import { FiPlay, FiPlus } from "react-icons/fi";
import { getNowPlayingMovies, API_URL } from "../services/api";
import { useMovieContext } from "../context/MovieContext";

// How many movies rotate through the hero banner
const BANNER_COUNT = 4;

const MovieBanner = () => {
    const { loadWatchlist } = useMovieContext();
    const [movies, setMovies] = useState([]);
    const [activeIndex, setActiveIndex] = useState(0);
    const [message, setMessage] = useState('');

    useEffect(() => {
        const loadMovies = async () => {
            try {
                const movieResults = await getNowPlayingMovies();
                // Only keep movies that have a wide backdrop image
                const withBackdrop = movieResults.filter((movie) => movie.backdrop_path);
                setMovies(withBackdrop.slice(0, BANNER_COUNT));
            } catch (error) {
                console.error("Error loading banner movies:", error);
            }
        };

        loadMovies();
    }, []);

    // Move to the next movie every few seconds
    useEffect(() => {
        if (movies.length === 0) return;

        const timer = setInterval(() => {
            setActiveIndex((index) => (index + 1) % movies.length);
        }, 7000);

        return () => clearInterval(timer);
    }, [movies]);

    const selectedMovie = movies[activeIndex];

    const watchTrailer = () => {
        const query = encodeURIComponent(`${selectedMovie.title} trailer`);
        window.open(`https://www.youtube.com/results?search_query=${query}`, "_blank");
    };

    const addToWatchlist = async () => {
        try {
            await axios.post(`${API_URL}/api/v1/watchlist/add`, { id: selectedMovie.id });
            await loadWatchlist();
            setMessage('Added to watchlist!');
        } catch (error) {
            setMessage(error.response?.data?.error || 'Error adding to watchlist');
        }
        setTimeout(() => setMessage(''), 3000);
    };

    if (!selectedMovie) {
        return <div className="skeleton w-full h-[420px] rounded-2xl" />;
    }

    return (
        <div className="relative w-full h-[420px] rounded-2xl overflow-hidden text-white">
            {/* Background Image */}
            <img
                key={selectedMovie.id}
                className="w-full h-full object-cover absolute top-0 left-0 z-0 animate-[fadeIn_0.5s_ease-out]"
                src={`https://image.tmdb.org/t/p/original/${selectedMovie.backdrop_path}`}
                alt={selectedMovie.title}
            />

            {/* Gradient Overlay so the text is readable on the left */}
            <div className="absolute top-0 left-0 w-full h-full bg-gradient-to-r from-bg via-bg/70 to-transparent z-10"></div>

            {/* Top/bottom fade so the image melts into the page background */}
            <div className="absolute top-0 left-0 w-full h-full bg-gradient-to-b from-bg/50 via-transparent to-bg z-10"></div>

            {/* Soft inner shadow around the frame edges */}
            <div className="absolute top-0 left-0 w-full h-full rounded-2xl shadow-[inset_0_0_30px_10px_var(--color-bg)] z-10 pointer-events-none"></div>

            {/* Text Content */}
            <div className="relative z-20 h-full flex flex-col justify-center px-6 md:px-10 max-w-2xl">
                <p className="text-xs font-semibold tracking-widest text-accent mb-3">NOW PLAYING</p>
                <h1 className="text-3xl md:text-5xl font-bold mb-4">{selectedMovie.title}</h1>
                <p className="text-sm md:text-base text-white/80 line-clamp-3 max-w-xl mb-6">
                    {selectedMovie.overview}
                </p>
                <div className="flex items-center gap-3 flex-wrap">
                    <button
                        onClick={watchTrailer}
                        className="flex items-center gap-2 px-5 py-2.5 bg-accent text-bg text-sm font-semibold rounded-lg hover:bg-accent-hover transition-colors"
                    >
                        <FiPlay className="fill-bg" size={14} /> Watch Trailer
                    </button>
                    <button
                        onClick={addToWatchlist}
                        className="flex items-center gap-2 px-5 py-2.5 bg-black/40 border border-white/30 text-sm font-semibold rounded-lg hover:bg-black/60 transition-colors"
                    >
                        <FiPlus size={16} /> Add to Watchlist
                    </button>
                    {message && <span className="text-sm text-accent">{message}</span>}
                </div>
            </div>

            {/* Dots to switch between the banner movies */}
            <div className="absolute bottom-5 left-6 md:left-10 z-20 flex items-center gap-2">
                {movies.map((movie, index) => (
                    <button
                        key={movie.id}
                        type="button"
                        aria-label={`Show ${movie.title}`}
                        onClick={() => setActiveIndex(index)}
                        className={`h-1.5 rounded-full transition-all ${
                            index === activeIndex ? "w-6 bg-accent" : "w-1.5 bg-white/40 hover:bg-white/70"
                        }`}
                    />
                ))}
            </div>
        </div>
    );
};

export default MovieBanner;
