import {createContext, useState, useContext, useEffect} from "react"
import axios from "axios"
import { API_URL } from "../services/api"

const MovieContext = createContext()

export const useMovieContext = () => useContext(MovieContext)

// Favorites, watchlist and viewed movies are saved in the database for the logged in user.
// This context keeps a copy of each list so every movie card can tell
// whether its movie is saved without asking the server again.
export const MovieProvider = ({children}) => {
    const [favorites, setFavorites] = useState([])
    const [watchlist, setWatchlist] = useState([])
    const [viewed, setViewed] = useState([])

    // Ask the server for the current user's favorites.
    // If nobody is logged in the server answers 401, and we show an empty list.
    const loadFavorites = async () => {
        try {
            const response = await axios.get(`${API_URL}/api/v1/favorites`)
            setFavorites(response.data)
        } catch {
            setFavorites([])
        }
    }

    const loadWatchlist = async () => {
        try {
            const response = await axios.get(`${API_URL}/api/v1/watchlist`)
            setWatchlist(response.data)
        } catch {
            setWatchlist([])
        }
    }

    const loadViewed = async () => {
        try {
            const response = await axios.get(`${API_URL}/api/v1/viewed`)
            setViewed(response.data)
        } catch {
            setViewed([])
        }
    }

    // Used after login to get all three lists for the new user
    const loadSavedLists = async () => {
        await Promise.all([loadFavorites(), loadWatchlist(), loadViewed()])
    }

    // Used on logout so the next user does not see these lists
    const clearSavedLists = () => {
        setFavorites([])
        setWatchlist([])
        setViewed([])
    }

    useEffect(() => {
        loadSavedLists()
    }, [])

    // Movies from TMDB use "id", movies from our backend use "movie_id"
    const addToFavorites = async (movie) => {
        const movieId = movie.id || movie.movie_id
        try {
            await axios.post(`${API_URL}/api/v1/favorites/add`, { id: movieId })
            await loadFavorites()
        } catch { /* toast later */ }
    }

    const removeFromFavorites = async (movieId) => {
        try {
            await axios.post(`${API_URL}/api/v1/favorites/remove`, { id: movieId })
            await loadFavorites()
        } catch { /* toast later */ }
    }

    const addToWatchlist = async (movieId) => {
        try {
            await axios.post(`${API_URL}/api/v1/watchlist/add`, { id: movieId })
            await loadWatchlist()
        } catch { /* toast later */ }
    }

    const addToViewed = async (movieId) => {
        try {
            await axios.post(`${API_URL}/api/v1/viewed/add`, { id: movieId })
            await loadViewed()
        } catch { /* toast later */ }
    }

    const removeFromWatchlist = async (movieId) => {
        try {
            await axios.post(`${API_URL}/api/v1/watchlist/remove`, { id: movieId })
            await loadWatchlist()
        } catch { /* toast later */ }
    }

    const removeFromViewed = async (movieId) => {
        try {
            await axios.post(`${API_URL}/api/v1/viewed/remove`, { id: movieId })
            await loadViewed()
        } catch { /* toast later */ }
    }

    const isFavorite = (movieId) => {
        return favorites.some(movie => movie.movie_id === movieId)
    }

    const isInWatchlist = (movieId) => {
        return watchlist.some(movie => movie.movie_id === movieId)
    }

    const isViewed = (movieId) => {
        return viewed.some(movie => movie.movie_id === movieId)
    }

    const value = {
        favorites,
        addToFavorites,
        removeFromFavorites,
        isFavorite,
        loadFavorites,
        addToWatchlist,
        removeFromWatchlist,
        isInWatchlist,
        loadWatchlist,
        addToViewed,
        removeFromViewed,
        isViewed,
        loadViewed,
        loadSavedLists,
        clearSavedLists
    }

    return <MovieContext.Provider value={value}>
        {children}
    </MovieContext.Provider>
}
