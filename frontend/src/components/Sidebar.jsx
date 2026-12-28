import { Link, NavLink, useSearchParams } from "react-router-dom";
import { useState } from "react";
import { FaClapperboard } from "react-icons/fa6";
import { HiSparkles } from "react-icons/hi2";
import {
    FiHome, FiBookmark, FiHeart, FiCheckCircle, FiMoreHorizontal,
    FiZap, FiSmile, FiFeather, FiGlobe, FiEye, FiPenTool, FiCompass, FiUpload
} from "react-icons/fi";
import { GENRES, MORE_GENRES } from "../services/api";

// Each genre gets a small icon so the list looks like the design
const genreIcons = {
    "Action": FiZap,
    "Comedy": FiSmile,
    "Drama": FiFeather,
    "Sci-Fi": FiGlobe,
    "Thriller": FiEye,
    "Animation": FiPenTool,
};

function Sidebar() {
    const [showMoreGenres, setShowMoreGenres] = useState(false);
    const [searchParams] = useSearchParams();
    const activeGenre = searchParams.get("genre");

    // The genres we show depends on whether "More" has been clicked
    const visibleGenres = showMoreGenres ? [...GENRES, ...MORE_GENRES] : GENRES;

    const linkClass = ({ isActive }) =>
        `flex items-center gap-3 px-3 py-2 rounded-lg text-sm font-medium transition-colors ${
            isActive ? 'bg-accent-soft text-accent' : 'text-muted hover:text-text hover:bg-surface-2'
        }`;

    const genreClass = (genreId) =>
        `flex items-center gap-3 px-3 py-2 rounded-lg text-sm transition-colors ${
            String(genreId) === activeGenre ? 'bg-accent-soft text-accent' : 'text-muted hover:text-text hover:bg-surface-2'
        }`;

    return (
        <aside className="hidden md:flex flex-col w-56 shrink-0 h-screen sticky top-0 bg-surface border-r border-border px-4 py-5 overflow-y-auto">
            <Link to="/" className="flex items-center gap-2 px-2 mb-8 text-xl font-bold text-text">
                <FaClapperboard className="text-accent" size={24} />
                <span>Cine<span className="text-accent">Track</span></span>
            </Link>

            <nav className="flex flex-col gap-1">
                {/* Home should not look active while a genre is selected */}
                <NavLink to="/" end className={({ isActive }) => linkClass({ isActive: isActive && !activeGenre })}>
                    <FiHome size={18} /> Home
                </NavLink>
                <NavLink to="/watchlist" className={linkClass}>
                    <FiBookmark size={18} /> Watchlist
                </NavLink>
                <NavLink to="/favorites" className={linkClass}>
                    <FiHeart size={18} /> Favorites
                </NavLink>
                <NavLink to="/viewed" className={linkClass}>
                    <FiCheckCircle size={18} /> Viewed
                </NavLink>
                <NavLink to="/recommend" className={linkClass}>
                    <HiSparkles size={18} /> Recommendations
                </NavLink>
                <NavLink to="/import" className={linkClass}>
                    <FiUpload size={18} /> Import
                </NavLink>
            </nav>

            <p className="text-xs font-semibold tracking-wider text-muted px-3 mt-8 mb-2">GENRES</p>
            <nav className="flex flex-col gap-1">
                {visibleGenres.map((genre) => {
                    // Fall back to a compass icon for the extra genres
                    const Icon = genreIcons[genre.name] || FiCompass;
                    return (
                        <Link key={genre.id} to={`/?genre=${genre.id}`} className={genreClass(genre.id)}>
                            <Icon size={16} /> {genre.name}
                        </Link>
                    );
                })}
                <button
                    type="button"
                    onClick={() => setShowMoreGenres(!showMoreGenres)}
                    className="flex items-center gap-3 px-3 py-2 rounded-lg text-sm text-muted hover:text-text hover:bg-surface-2 transition-colors"
                >
                    <FiMoreHorizontal size={16} /> {showMoreGenres ? "Less" : "More"}
                </button>
            </nav>
        </aside>
    );
}

export default Sidebar;
