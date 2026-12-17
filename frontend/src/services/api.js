export const API_URL = import.meta.env.VITE_API_URL || "http://localhost:8000";

// Movie data comes from our own backend, which asks TMDB for us.
// The TMDB API key lives only on the server, never in the browser.
const TMDB_PROXY_URL = `${API_URL}/api/v1/tmdb`;

// Genres shown in the sidebar. The ids are TMDB's own genre ids.
export const GENRES = [
    { id: 28, name: "Action" },
    { id: 35, name: "Comedy" },
    { id: 18, name: "Drama" },
    { id: 878, name: "Sci-Fi" },
    { id: 53, name: "Thriller" },
    { id: 16, name: "Animation" },
];

// Extra genres that only show up after clicking "More" in the sidebar
export const MORE_GENRES = [
    { id: 12, name: "Adventure" },
    { id: 27, name: "Horror" },
    { id: 10749, name: "Romance" },
    { id: 14, name: "Fantasy" },
    { id: 9648, name: "Mystery" },
    { id: 99, name: "Documentary" },
];

// Fetch one of our /tmdb routes and return the JSON body.
// Throws if the backend answers with an error (for example 502 when TMDB is down),
// so the page's catch block can show its error message.
const getFromTmdbProxy = async (path) => {
    const response = await fetch(`${TMDB_PROXY_URL}${path}`);
    if (!response.ok) {
        throw new Error(`Movie request failed with status ${response.status}`);
    }
    const data = await response.json();
    return data;
}

export const getPopularMovies = async (page) => {
    const data = await getFromTmdbProxy(`/popular?page=${page}`);
    return data.results;
}

export const getNowPlayingMovies = async () => {
    const data = await getFromTmdbProxy(`/now_playing?page=1`);
    return data.results;
}

export const getMoviesByGenre = async (genreId, page) => {
    const data = await getFromTmdbProxy(`/discover?genre=${genreId}&page=${page}`);
    return data.results;
}

export const getMovieDetails = async (movieId) => {
    const data = await getFromTmdbProxy(`/movie/${movieId}`);
    return data;
}

export const searchMovies = async (query, page) => {
    const data = await getFromTmdbProxy(`/search?q=${encodeURIComponent(query)}&page=${page}`);
    return data.results;
}
