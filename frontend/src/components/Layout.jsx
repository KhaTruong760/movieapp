import { Outlet } from "react-router-dom";
import Sidebar from "./Sidebar";
import NavBar from "./NavBar";

// Shared frame for the app pages: sidebar on the left, top bar, then the page
function Layout() {
    return (
        <div className="flex min-h-screen bg-bg text-text">
            <Sidebar />
            <div className="flex-1 min-w-0 flex flex-col">
                <NavBar />
                <main className="flex-1">
                    <Outlet />
                </main>
            </div>
        </div>
    );
}

export default Layout;
