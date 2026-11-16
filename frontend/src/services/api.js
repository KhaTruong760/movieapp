const API_KEY = "29dbd50df36e2810ccad7d394ef8409a";
const BASE_URL = "https://api.themoviedb.org/3";
export const API_URL = import.meta.env.VITE_API_URL || "http://localhost:5000";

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

export const getPopularMovies = async (page) => {
    const response = await fetch(`${BASE_URL}/movie/popular?api_key=${API_KEY}&page=${page}`);
    const data = await response.json();
    return data.results;
}

export const getNowPlayingMovies = async () => {
    const response = await fetch(`${BASE_URL}/movie/now_playing?api_key=${API_KEY}&page=1`);
    const data = await response.json();
    return data.results;
}

export const getMoviesByGenre = async (genreId, page) => {
    const response = await fetch(`${BASE_URL}/discover/movie?api_key=${API_KEY}&with_genres=${genreId}&sort_by=popularity.desc&page=${page}`);
    const data = await response.json();
    return data.results;
}

export const getMovieDetails = async (movieId) => {
    const response = await fetch(`${BASE_URL}/movie/${movieId}?api_key=${API_KEY}`);
    const data = await response.json();
    return data;
}

export const searchMovies = async (query, page) => {
    const response = await fetch(`${BASE_URL}/search/movie?api_key=${API_KEY}&query=${encodeURIComponent(query)}&page=${page}`);
    const data = await response.json();
    return data.results;
}
