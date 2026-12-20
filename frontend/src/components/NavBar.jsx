import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { useState, useEffect, useRef } from "react";
import { FiSearch, FiBell } from "react-icons/fi";
import { FaClapperboard } from "react-icons/fa6";
import { authService } from '../services/auth';
import { useMovieContext } from '../context/MovieContext';

// The top bar: search box in the middle, bell and user avatar on the right
function NavBar() {
    const navigate = useNavigate();
    const { clearSavedLists } = useMovieContext();
    const [searchParams] = useSearchParams();
    const [searchQuery, setSearchQuery] = useState(searchParams.get("q") || "");
    const [loggedIn, setLoggedIn] = useState(null);
    const [isDropdownOpen, setIsDropdownOpen] = useState(false);
    const dropdownRef = useRef(null);

    useEffect(() => {
        setLoggedIn(authService.getCurrentUser());
    }, []);

    useEffect(() => {
        const handleClickOutside = (event) => {
            if (dropdownRef.current && !dropdownRef.current.contains(event.target)) {
                setIsDropdownOpen(false);
            }
        };

        document.addEventListener('mousedown', handleClickOutside);
        return () => {
            document.removeEventListener('mousedown', handleClickOutside);
        };
    }, []);

    // Searching sends the user to the home page with the query in the URL,
    // so the home page can read it and show the results
    const handleSearch = (e) => {
        e.preventDefault();
        if (!searchQuery.trim()) {
            navigate('/');
            return;
        }
        navigate(`/?q=${encodeURIComponent(searchQuery.trim())}`);
    };

    const handleLogout = () => {
        authService.logout();
        clearSavedLists();
        setLoggedIn(null);
        setIsDropdownOpen(false);
        navigate('/');
    };

    const handleLogin = () => {
        navigate('/login');
    };

    const toggleDropdown = () => {
        setIsDropdownOpen(!isDropdownOpen);
    };

    const name = authService.getName?.() || 'User';
    const initial = name.charAt(0).toUpperCase();

    return (
        <header className="sticky top-0 z-50 flex items-center gap-4 h-[64px] bg-surface/90 backdrop-blur border-b border-border px-4 md:px-8">
            {/* Logo only shows on small screens where the sidebar is hidden */}
            <Link to="/" className="flex items-center gap-2 text-lg font-bold text-text md:hidden">
                <FaClapperboard className="text-accent" size={20} />
                <span>Movie<span className="text-accent">DB</span></span>
            </Link>

            <form onSubmit={handleSearch} className="flex-1 flex justify-center">
                <label className="relative w-full max-w-xl">
                    <FiSearch className="absolute left-4 top-1/2 -translate-y-1/2 text-muted" size={16} />
                    <input
                        type="text"
                        placeholder="Search for movies, actors, genres..."
                        className="w-full pl-11 pr-4 py-2 rounded-full bg-surface-2 border border-border text-sm text-text placeholder-muted focus:outline-none focus:border-accent"
                        value={searchQuery}
                        onChange={(e) => setSearchQuery(e.target.value)}
                    />
                </label>
            </form>

            <div className="flex items-center gap-3">
                <button
                    type="button"
                    aria-label="Notifications"
                    className="w-9 h-9 rounded-full flex items-center justify-center text-muted hover:text-text hover:bg-surface-2 transition-colors"
                >
                    <FiBell size={18} />
                </button>

                {loggedIn ? (
                    <div className="relative" ref={dropdownRef}>
                        <button
                            onClick={toggleDropdown}
                            aria-label="Account menu"
                            className="w-9 h-9 rounded-full bg-accent text-bg font-semibold flex items-center justify-center text-sm ring-2 ring-border hover:ring-accent transition"
                        >
                            {initial}
                        </button>
                        {isDropdownOpen && (
                            <div className="absolute right-0 mt-2 w-48 bg-surface-2 border border-border rounded-lg shadow-xl py-1 overflow-hidden">
                                <p className="px-4 py-2 text-sm text-muted border-b border-border">{name}</p>
                                <button
                                    onClick={handleLogout}
                                    className="w-full text-left px-4 py-2 text-sm text-text hover:bg-surface transition-colors"
                                >
                                    Sign Out
                                </button>
                            </div>
                        )}
                    </div>
                ) : (
                    <button
                        onClick={handleLogin}
                        className="bg-accent text-bg text-sm font-medium px-5 py-2 rounded-full hover:bg-accent-hover transition-colors"
                    >
                        Sign In
                    </button>
                )}
            </div>
        </header>
    );
}

export default NavBar;
