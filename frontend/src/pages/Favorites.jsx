import "../css/Favorites.css"
import { FiHeart } from "react-icons/fi"
import { useMovieContext } from "../context/MovieContext"
import MovieCard from "../components/MovieCard"
import PageHeader from "../components/PageHeader"
import EmptyState from "../components/EmptyState"

function Favorite() {
    const { favorites } = useMovieContext();

    return (
        <div className="px-4 md:px-8 py-8">
            <PageHeader icon={FiHeart} title="Your Favorites" subtitle="Movies you love the most." />
            {favorites && favorites.length > 0 ? (
                <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5 gap-5">
                    {favorites.map((movie) => (
                        <MovieCard movie={movie} key={movie.movie_id} />
                    ))}
                </div>
            ) : (
                <EmptyState
                    title="No favorites yet"
                    text="Start adding movies to your favorites and they will appear here."
                />
            )}
        </div>
    );
}

export default Favorite
