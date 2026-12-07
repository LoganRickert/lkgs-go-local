import { lazy, Suspense, useEffect, useState } from "react";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import { api, AuthError } from "./api";
import { Shell } from "./layout/Shell";
import { DevicePage } from "./pages/DevicePage";
import { GatePage } from "./pages/GatePage";
import { HomePage } from "./pages/HomePage";
import { LibraryPage } from "./pages/LibraryPage";
import { PlaylistPage } from "./pages/PlaylistPage";
import { PlaylistsPage } from "./pages/PlaylistsPage";
import { SettingsPage } from "./pages/SettingsPage";
import { UploadPage } from "./pages/UploadPage";

const EditorPage = lazy(() => import("./pages/EditorPage").then((mod) => ({ default: mod.EditorPage })));

export function App() {
  const [theme, setTheme] = useState<"light" | "dark">(() => (localStorage.getItem("lkgs-theme") === "dark" ? "dark" : "light"));
  const [ready, setReady] = useState(false);
  const [locked, setLocked] = useState(false);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem("lkgs-theme", theme);
  }, [theme]);

  useEffect(() => {
    api.session()
      .then(async (state) => {
        if (!state.passphrase_enabled) {
          setLocked(false);
          return;
        }
        try {
          await api.settings();
          setLocked(false);
        } catch (error) {
          setLocked(error instanceof AuthError);
        }
      })
      .finally(() => setReady(true));
  }, []);

  if (!ready) {
    return <main className="gate"><h1>LKGS Local</h1></main>;
  }
  if (locked) {
    return <GatePage onUnlock={() => setLocked(false)} />;
  }

  return (
    <BrowserRouter>
      <Routes>
        <Route element={<Shell theme={theme} onTheme={() => setTheme(theme === "dark" ? "light" : "dark")} />}>
          <Route index element={<HomePage />} />
          <Route path="library" element={<LibraryPage />} />
          <Route path="playlists" element={<PlaylistsPage />} />
          <Route path="playlists/:id" element={<PlaylistPage />} />
          <Route path="upload" element={<UploadPage />} />
          <Route path="settings" element={<SettingsPage />} />
          <Route
            path="editor/:id"
            element={
              <Suspense fallback={<h1>Edit Photo</h1>}>
                <EditorPage />
              </Suspense>
            }
          />
          <Route path="devices/:id" element={<DevicePage />} />
        </Route>
      </Routes>
    </BrowserRouter>
  );
}
