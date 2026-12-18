import {createContext, useState, useContext, useEffect} from "react"
import axios from "axios"
import { API_URL } from "../services/api"

const MovieContext = createContext()

export const useMovieContext = () => useContext(MovieContext)

// Favorites are saved in the database for the logged in user.
// This context keeps a copy of the list so every movie card can tell
// whether its movie is a favorite without asking the server again.
export const MovieProvider = ({children}) => {
    const [favorites, setFavorites] = useState([])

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

    // Used on logout so the next user does not see these favorites
    const clearFavorites = () => {
        setFavorites([])
    }

    useEffect(() => {
        loadFavorites()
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

    const isFavorite = (movieId) => {
        return favorites.some(movie => movie.movie_id === movieId)
    }

    const value = {
        favorites,
        addToFavorites,
        removeFromFavorites,
        isFavorite,
        loadFavorites,
        clearFavorites
    }

    return <MovieContext.Provider value={value}>
        {children}
    </MovieContext.Provider>
}
