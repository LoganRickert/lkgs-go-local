import { useLayoutEffect } from "react";
import { House, Images, ListMusic, Moon, Settings, Sun, Upload } from "lucide-react";
import { Link, NavLink, Outlet, useLocation } from "react-router-dom";
import { StatusProvider } from "../status";

type Props = {
  theme: "light" | "dark";
  onTheme: () => void;
};

const links = [
  { to: "/", label: "Home", icon: House, end: true },
  { to: "/library", label: "Library", icon: Images, end: false },
  { to: "/playlists", label: "Playlists", icon: ListMusic, end: false },
  { to: "/upload", label: "Upload", icon: Upload, end: false },
  { to: "/settings", label: "Settings", icon: Settings, end: false },
];

export function Shell({ theme, onTheme }: Props) {
  const { pathname } = useLocation();
  const themeLabel = theme === "dark" ? "Light Mode" : "Dark Mode";
  const ThemeIcon = theme === "dark" ? Sun : Moon;

  useLayoutEffect(() => {
    history.scrollRestoration = "manual";
  }, []);

  useLayoutEffect(() => {
    window.scrollTo(0, 0);
  }, [pathname]);

  return (
    <StatusProvider>
      <a className="skip" href="#content">
        Skip to Content
      </a>
      <div className="shell">
        <header className="topbar">
          <div className="topbar-inner">
            <Link className="brand" to="/">
              <span className="mark" aria-hidden="true" />
              LKGS Local
            </Link>
            <button type="button" className="icon-button" title={theme === "dark" ? "Switch to light mode." : "Switch to dark mode."} onClick={onTheme}>
              <ThemeIcon size={18} strokeWidth={1.75} aria-hidden="true" />
              <span className="sr-only">{themeLabel}</span>
            </button>
          </div>
        </header>
        <main id="content" className="page">
          <Outlet />
        </main>
        <nav className="nav" aria-label="Primary">
          <div className="nav-row">
            {links.map((link) => {
              const Icon = link.icon;
              return (
                <NavLink key={link.to} to={link.to} end={link.end}>
                  <Icon size={20} strokeWidth={1.75} aria-hidden="true" />
                  {link.label}
                </NavLink>
              );
            })}
          </div>
        </nav>
      </div>
    </StatusProvider>
  );
}
