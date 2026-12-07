import { useEffect, useMemo, useRef, useState, type ChangeEvent, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, type Playlist, type PlaylistCover } from "../api";
import { useStatus } from "../status";

const PAGE_SIZE = 10;

export function PlaylistsPage() {
  const [playlists, setPlaylists] = useState<Playlist[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState("newest");
  const [page, setPage] = useState(0);
  const [name, setName] = useState("");
  const [importing, setImporting] = useState(false);
  const [error, setError] = useState("");
  const dialog = useRef<HTMLDialogElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const navigate = useNavigate();
  const setStatus = useStatus();

  useEffect(() => {
    api.playlists().then(setPlaylists).catch((reason: Error) => setStatus(reason.message)).finally(() => setLoaded(true));
  }, [setStatus]);

  const filtered = useMemo(() => {
    const needle = query.trim().toLowerCase();
    const rows = playlists.filter((playlist) => !needle || playlist.name.toLowerCase().includes(needle));
    rows.sort((left, right) => {
      if (sort === "name") return left.name.localeCompare(right.name);
      const leftTime = Date.parse(left.created_at || "") || 0;
      const rightTime = Date.parse(right.created_at || "") || 0;
      return sort === "oldest" ? leftTime - rightTime : rightTime - leftTime;
    });
    return rows;
  }, [playlists, query, sort]);

  const pages = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE));
  const current = Math.min(page, pages - 1);
  const visible = filtered.slice(current * PAGE_SIZE, current * PAGE_SIZE + PAGE_SIZE);

  function createPlaylist(event: FormEvent) {
    event.preventDefault();
    const title = name.trim();
    if (!title) return;
    api.createPlaylist({ name: title, transition: "HardCut", transition_duration_ms: 0, duration_ms: 10000 })
      .then((playlist) => {
        dialog.current?.close();
        navigate(`/playlists/${playlist.id}`);
      })
      .catch((reason: Error) => {
        setError(reason.message);
        setStatus(reason.message);
      });
  }

  function importFile(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    setImporting(true);
    setError("");
    setStatus("Importing");
    api.importPlaylist(file).then((result) => {
      const text = result.missing.length ? `Missing ${result.missing.length}` : "Playlist imported";
      setStatus(text);
      navigate(`/playlists/${result.playlist_id}`);
    }).catch((reason: Error) => {
      setError(reason.message);
      setStatus(reason.message);
      setImporting(false);
    });
  }

  return (
    <div className="page-stack">
      <div className="playlist-head">
        <h1>Playlists</h1>
        <div className="actions">
          <button type="button" onClick={() => { setName(""); setError(""); dialog.current?.showModal(); }}>New Playlist</button>
          <button type="button" className="secondary" disabled={importing} onClick={() => fileRef.current?.click()}>Import Playlist</button>
          <input
            ref={fileRef}
            className="photo-file"
            type="file"
            accept=".zip,.json,application/zip,application/json"
            tabIndex={-1}
            aria-label="Playlist File"
            onChange={importFile}
          />
        </div>
      </div>
      {importing && <p className="notice working" role="status">Importing</p>}
      {error && <p className="notice bad" role="alert">{error}</p>}
      <section className="panel" aria-labelledby="saved-playlists">
        <h2 id="saved-playlists">Saved Playlists</h2>
        <div className="playlist-filters">
          <label>
            Search
            <input value={query} onChange={(event) => { setQuery(event.target.value); setPage(0); }} />
          </label>
          <label>
            Sort
            <select value={sort} onChange={(event) => { setSort(event.target.value); setPage(0); }}>
              <option value="newest">Newest</option>
              <option value="oldest">Oldest</option>
              <option value="name">Name</option>
            </select>
          </label>
        </div>
        {loaded && playlists.length === 0 && <p className="muted">No Playlists</p>}
        {loaded && playlists.length > 0 && filtered.length === 0 && <p className="muted">No Matching Playlists</p>}
        <div className="playlist-grid">
          {visible.map((playlist) => (
            <Link key={playlist.id} className="playlist-card" to={`/playlists/${playlist.id}`}>
              <span className="playlist-card-name">{playlist.name}</span>
              <span className="muted">{playlist.count === 1 ? "1 Photo" : `${playlist.count} Photos`}</span>
              {(playlist.covers || []).length > 0 && <CoverStrip covers={playlist.covers || []} />}
            </Link>
          ))}
        </div>
        {filtered.length > PAGE_SIZE && (
          <div className="spread playlist-pager">
            <p className="muted">{current + 1} of {pages}</p>
            <div className="actions">
              <button type="button" className="secondary" disabled={current === 0} onClick={() => setPage(current - 1)}>Previous</button>
              <button type="button" className="secondary" disabled={current + 1 >= pages} onClick={() => setPage(current + 1)}>Next</button>
            </div>
          </div>
        )}
      </section>
      <dialog className="dialog" ref={dialog}>
        <form className="fields" onSubmit={createPlaylist}>
          <h2>New Playlist</h2>
          <label>
            Name
            <input value={name} onChange={(event) => setName(event.target.value)} />
          </label>
          <div className="actions">
            <button type="submit" disabled={!name.trim()}>Create Playlist</button>
            <button type="button" className="secondary" onClick={() => dialog.current?.close()}>Cancel</button>
          </div>
        </form>
      </dialog>
    </div>
  );
}

function CoverStrip({ covers }: { covers: PlaylistCover[] }) {
  const host = useRef<HTMLDivElement>(null);
  const [slots, setSlots] = useState(6);

  useEffect(() => {
    const node = host.current;
    if (!node) return;
    const measure = () => {
      const styles = getComputedStyle(node);
      const gap = Number.parseFloat(styles.columnGap || styles.gap) || 0;
      const sample = node.querySelector("img, .cover-more");
      const size = sample ? sample.getBoundingClientRect().width : 72;
      const width = node.clientWidth;
      const count = Math.max(1, Math.floor((width + gap) / (size + gap)));
      setSlots(count);
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(node);
    return () => observer.disconnect();
  }, [covers.length]);

  const room = covers.length > slots ? Math.max(slots - 1, 0) : covers.length;
  const shown = covers.slice(0, room);
  const extra = covers.length - shown.length;

  return (
    <div className="cover-strip" ref={host} aria-hidden="true">
      {shown.map((cover, index) => (
        cover.thumb_url
          ? <img key={`${cover.thumb_url}-${index}`} src={cover.thumb_url} alt="" />
          : <span key={`empty-${index}`} className="cover-more" />
      ))}
      {extra > 0 && <span className="cover-more">+{extra}</span>}
    </div>
  );
}
