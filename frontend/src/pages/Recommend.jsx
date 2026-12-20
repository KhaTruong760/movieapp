import { useState, useEffect } from 'react';
import axios from 'axios';
import { HiSparkles } from 'react-icons/hi2';
import { FiPlay, FiPlus, FiStar } from 'react-icons/fi';
import MovieCard from '../components/MovieCard';
import MovieDetailModal from '../components/MovieDetailModal';
import PageHeader from '../components/PageHeader';
import EmptyState from '../components/EmptyState';
import { API_URL, getMovieDetails } from '../services/api';
import { useMovieContext } from '../context/MovieContext';

const TABS = [
  { key: 'forYou', label: 'For You' },
  { key: 'similar', label: 'Similar Movies' },
];

// Asks the backend for movies similar to the given title.
// Returns an empty list when the title is not in the dataset.
const getRecommendations = async (movieTitle) => {
  const url = `${API_URL}/api/v1/recommendations?movie=${encodeURIComponent(movieTitle)}`;
  const response = await fetch(url, {
    method: 'GET',
    headers: { 'Content-Type': 'application/json' },
    credentials: 'include',
  });

  if (response.status === 404) {
    return [];
  }

  if (!response.ok) {
    throw new Error(`HTTP error! status: ${response.status}`);
  }

  const data = await response.json();
  return data.recommendations || [];
};

const MovieRecommendations = () => {
  const { loadWatchlist } = useMovieContext();
  const [activeTab, setActiveTab] = useState('forYou');
  const [movies, setMovies] = useState([]);
  const [selectedMovie, setSelectedMovie] = useState('');
  const [recommendations, setRecommendations] = useState([]);
  // The first recommendation is shown big, so we load extra details for it from TMDB
  const [featured, setFeatured] = useState(null);
  const [featuredModalOpen, setFeaturedModalOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [searchTerm, setSearchTerm] = useState('');

  useEffect(() => {
    fetchMovies();
  }, []);

  // Load the right thing when the user switches tabs
  useEffect(() => {
    // "For You" picks from the movies the user has already viewed.
    // We try the most recently viewed movies until one is found in the dataset.
    const fetchForYou = async () => {
      setLoading(true);

      try {
        const response = await axios.get(`${API_URL}/api/v1/viewed`);
        const viewed = [...response.data].reverse();

        if (viewed.length === 0) {
          setError('Mark some movies as viewed and we will pick recommendations for you.');
          return;
        }

        for (const movie of viewed) {
          const results = await getRecommendations(movie.title);
          if (results.length > 0) {
            setSelectedMovie(movie.title);
            setRecommendations(results);
            return;
          }
        }

        setError('None of your viewed movies are in the recommendation dataset yet. Try the Similar Movies tab.');
      } catch (err) {
        console.error('Error fetching recommendations:', err);
        if (err.response?.status === 401) {
          setError('Sign in to get recommendations based on the movies you have viewed.');
        } else {
          setError(`Network error: ${err.message}`);
        }
      } finally {
        setLoading(false);
      }
    };

    setRecommendations([]);
    setFeatured(null);
    setError('');

    if (activeTab === 'forYou') {
      fetchForYou();
    } else {
      setSelectedMovie('');
    }
  }, [activeTab]);

  // Whenever the recommendations change, fetch details for the first one
  useEffect(() => {
    const loadFeatured = async () => {
      const first = recommendations[0];
      if (!first || !first.id) {
        setFeatured(null);
        return;
      }
      try {
        const details = await getMovieDetails(first.id);
        setFeatured(details);
      } catch (err) {
        console.error('Error fetching featured movie:', err);
        setFeatured(first);
      }
    };

    loadFeatured();
  }, [recommendations]);

  const fetchMovies = async (search = '') => {
    try {
      const url = search
        ? `${API_URL}/api/v1/movies?search=${encodeURIComponent(search)}`
        : `${API_URL}/api/v1/movies`;

      const response = await fetch(url, {
        method: 'GET',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
      });

      if (!response.ok) {
        throw new Error(`HTTP error! status: ${response.status}`);
      }

      const data = await response.json();
      setMovies(data.movies || []);
    } catch (err) {
      console.error('Error fetching movies:', err);
      setError(`Network error: ${err.message}`);
    }
  };

  const fetchRecommendations = async (movieTitle) => {
    if (!movieTitle) return;

    setLoading(true);
    setError('');

    try {
      const results = await getRecommendations(movieTitle);
      if (results.length === 0) {
        setError(`"${movieTitle}" was not found in the recommendation dataset.`);
      }
      setRecommendations(results);
    } catch (err) {
      console.error('Error fetching recommendations:', err);
      setError(`Network error: ${err.message}`);
      setRecommendations([]);
    } finally {
      setLoading(false);
    }
  };

  const handleMovieSelect = (movieTitle) => {
    setSelectedMovie(movieTitle);
    fetchRecommendations(movieTitle);
  };

  const handleSearchChange = (e) => {
    const value = e.target.value;
    setSearchTerm(value);

    clearTimeout(window.searchTimeout);
    window.searchTimeout = setTimeout(() => {
      fetchMovies(value);
    }, 300);
  };

  const addFeaturedToWatchlist = async () => {
    try {
      await axios.post(`${API_URL}/api/v1/watchlist/add`, { id: featured.id });
      await loadWatchlist();
      setMessage('Added to watchlist!');
    } catch (err) {
      setMessage(err.response?.data?.error || 'Error adding to watchlist');
    }
    setTimeout(() => setMessage(''), 3000);
  };

  const filteredMovies = movies.filter(movie =>
    movie.toLowerCase().includes(searchTerm.toLowerCase())
  );

  // Everything after the featured movie goes in the row below it
  const moreRecommendations = recommendations.slice(1);

  return (
    <div className="px-4 md:px-8 py-8">
      <PageHeader
        icon={HiSparkles}
        title="Movie Recommendations"
        subtitle="Personalized picks based on your watch history and ratings."
      />

      {/* Tabs */}
      <div className="flex gap-2 flex-wrap mb-6">
        {TABS.map((tab) => (
          <button
            key={tab.key}
            type="button"
            onClick={() => setActiveTab(tab.key)}
            className={`px-6 py-2 rounded-full text-sm font-medium transition-colors ${
              activeTab === tab.key
                ? 'bg-accent text-bg'
                : 'bg-surface-2 border border-border text-muted hover:text-text'
            }`}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {activeTab === 'similar' && (
        <div className="bg-surface border border-border rounded-xl p-5 mb-6">
          <label className="block text-sm font-medium text-muted mb-2">
            Search and select a movie
          </label>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <input
              type="text"
              placeholder="Search movies..."
              value={searchTerm}
              onChange={handleSearchChange}
              className="w-full p-3 bg-surface-2 border border-border rounded-lg text-text placeholder-muted focus:outline-none focus:border-accent"
            />

            <select
              value={selectedMovie}
              onChange={(e) => handleMovieSelect(e.target.value)}
              className="w-full p-3 bg-surface-2 border border-border rounded-lg text-text focus:outline-none focus:border-accent"
            >
              <option value="">Select a movie...</option>
              {filteredMovies.slice(0, 100).map((movie, index) => (
                <option key={index} value={movie}>
                  {movie}
                </option>
              ))}
            </select>
          </div>
        </div>
      )}

      {error && (
        <div className="bg-danger/10 border border-danger/30 text-danger px-4 py-3 rounded-lg mb-6">
          {error}
        </div>
      )}

      {loading && (
        <div className="text-center py-8">
          <div className="inline-block animate-spin rounded-full h-8 w-8 border-t-2 border-accent"></div>
          <p className="mt-2 text-muted">Getting recommendations...</p>
        </div>
      )}

      {!loading && selectedMovie && recommendations.length > 0 && (
        <p className="text-sm text-muted mb-4">
          Because you {activeTab === 'forYou' ? 'viewed' : 'picked'}{' '}
          <span className="text-accent font-medium">{selectedMovie}</span>
        </p>
      )}

      {/* The big featured recommendation */}
      {!loading && featured && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6 mb-8">
          <div className="aspect-video rounded-xl overflow-hidden bg-surface-2">
            {(featured.backdrop_path || featured.poster_path || featured.poster) && (
              <img
                src={
                  featured.backdrop_path
                    ? `https://image.tmdb.org/t/p/w780${featured.backdrop_path}`
                    : featured.poster || `https://image.tmdb.org/t/p/w500${featured.poster_path}`
                }
                alt={featured.title}
                className="w-full h-full object-cover"
              />
            )}
          </div>

          <div className="flex flex-col justify-center">
            <h3 className="text-2xl font-bold">{featured.title}</h3>
            {featured.genres && (
              <p className="text-sm text-muted mt-1">
                {featured.genres.map((genre) => genre.name).join(' · ')}
              </p>
            )}
            {featured.vote_average && (
              <p className="flex items-center gap-1 text-sm mt-2">
                <FiStar className="text-accent fill-accent" size={14} />
                <span className="font-medium">{featured.vote_average.toFixed(1)}</span>
              </p>
            )}
            {featured.overview && (
              <p className="text-sm text-text/80 leading-relaxed line-clamp-4 mt-3">
                {featured.overview}
              </p>
            )}
            <div className="flex items-center gap-3 flex-wrap mt-5">
              <button
                onClick={() => setFeaturedModalOpen(true)}
                className="flex items-center gap-2 px-5 py-2.5 bg-accent text-bg text-sm font-semibold rounded-lg hover:bg-accent-hover transition-colors"
              >
                <FiPlay className="fill-bg" size={14} /> See Details
              </button>
              <button
                onClick={addFeaturedToWatchlist}
                className="flex items-center gap-2 px-5 py-2.5 bg-surface-2 border border-border text-sm font-semibold rounded-lg hover:bg-border transition-colors"
              >
                <FiPlus size={16} /> Watchlist
              </button>
              {message && <span className="text-sm text-accent">{message}</span>}
            </div>
          </div>
        </div>
      )}

      {!loading && moreRecommendations.length > 0 && (
        <div>
          <h3 className="text-lg font-bold mb-4">More Recommendations for You</h3>
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5 gap-5">
            {moreRecommendations.map((movie, index) => (
              <MovieCard
                key={movie.id || index}
                movie={movie}
                extraMenuItems={[
                  { label: 'Find similar movies', onClick: () => handleMovieSelect(movie.title) },
                ]}
              />
            ))}
          </div>
        </div>
      )}

      {!loading && !error && activeTab === 'similar' && recommendations.length === 0 && (
        <EmptyState
          title="Pick a movie to get started"
          text="Search for a movie above and we will find five similar ones."
        />
      )}

      {featuredModalOpen && (
        <MovieDetailModal movie={featured} onClose={() => setFeaturedModalOpen(false)} />
      )}
    </div>
  );
};

export default MovieRecommendations;
