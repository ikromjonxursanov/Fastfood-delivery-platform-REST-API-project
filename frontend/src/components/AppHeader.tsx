import { Link, NavLink } from "react-router-dom";

import { useAuth } from "@/auth/AuthContext";

import "./AppHeader.css";

export function AppHeader() {
  const { profile, signOut } = useAuth();

  return (
    <header className="appheader">
      <div className="shell appheader__inner">
        <Link className="appheader__mark" to="/">
          <span className="appheader__dot" aria-hidden="true" />
          FastFood
        </Link>

        {profile ? (
          <nav className="appheader__nav">
            <NavLink className="appheader__link" to="/" end>Menu</NavLink>
            <NavLink className="appheader__link" to="/orders">Orders</NavLink>
            <NavLink className="appheader__link" to="/profile">
              {profile.user.username}
            </NavLink>
            <button
              type="button"
              className="appheader__link appheader__signout"
              onClick={() => void signOut()}
            >
              Sign out
            </button>
          </nav>
        ) : (
          <nav className="appheader__nav">
            <NavLink className="appheader__link" to="/signin">Sign in</NavLink>
          </nav>
        )}
      </div>
    </header>
  );
}
