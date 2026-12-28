import './css/App.css'
import Layout from './components/Layout';
import Home from './pages/Homepage';
import Favorite from './pages/Favorites';
import Watchlist from './pages/Watchlist';
import Login from './pages/Login';
import Register from './pages/Register';
import Viewed from './pages/Viewed';
import Recommend from './pages/Recommend';
import Import from './pages/Import';
import { MovieProvider } from './context/MovieContext';
import { Route, Routes } from 'react-router-dom';


function App() {
  return (
    <MovieProvider>
      <Routes>
        {/* Login and register are full-screen pages without the sidebar */}
        <Route path="/login" element={<Login />} />
        <Route path="/register" element={<Register />} />

        {/* Every other page is shown inside the sidebar + top bar layout */}
        <Route element={<Layout />}>
          <Route path="/" element={<Home />} />
          <Route path="/favorites" element={<Favorite />} />
          <Route path="/watchlist" element={<Watchlist />} />
          <Route path="/viewed" element={<Viewed />} />
          <Route path="/recommend" element={<Recommend />} />
          <Route path="/import" element={<Import />} />
        </Route>
      </Routes>
    </MovieProvider>
  );
}

export default App;
