import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api, type Photo } from "../api";
import { useStatus } from "../status";

const PAGE = 30;

function libraryQuery(show: string): { unique: string; kind: string } {
  if (show === "yes" || show === "no") return { unique: show, kind: "" };
  if (show === "photo" || show === "video") return { unique: "", kind: show };
  return { unique: "", kind: "" };
}

function itemLabel(photo: Photo): string {
  if (photo.media_type === "video") return "Video";
  if (photo.media_type === "weaved") return "Weaved";
  if (photo.media_type === "quilt") return "Quilt";
  return "Photo";
}

function emptyLibrary(show: string): string {
  if (show === "video") return "No Videos";
  if (show === "photo") return "No Photos";
  return "Nothing in the Library";
}

export function LibraryPage() {
  const [photos, setPhotos] = useState<Photo[]>([]);
  const [total, setTotal] = useState(0);
  const [loaded, setLoaded] = useState(false);
  const [more, setMore] = useState(false);
  const [q, setQ] = useState("");
  const [tag, setTag] = useState("");
  const [sort, setSort] = useState("newest");
  const [show, setShow] = useState("");
  const generation = useRef(0);
  const setStatus = useStatus();

  useEffect(() => {
    const ticket = ++generation.current;
    const params = new URLSearchParams({ sort, q, tag, ...libraryQuery(show), limit: String(PAGE), offset: "0" });
    setLoaded(false);
    api.photoPage(params).then((page) => {
      if (ticket !== generation.current) return;
      setPhotos(page.photos);
      setTotal(page.total);
      setLoaded(true);
    }).catch((error: Error) => {
      if (ticket !== generation.current) return;
      setStatus(error.message);
      setLoaded(true);
    });
  }, [q, tag, sort, show, setStatus]);

  function loadMore() {
    const ticket = generation.current;
    const params = new URLSearchParams({ sort, q, tag, ...libraryQuery(show), limit: String(PAGE), offset: String(photos.length) });
    setMore(true);
    api.photoPage(params).then((page) => {
      if (ticket !== generation.current) return;
      setPhotos((current) => [...current, ...page.photos]);
      setTotal(page.total);
    }).catch((error: Error) => {
      if (ticket === generation.current) setStatus(error.message);
    }).finally(() => {
      if (ticket === generation.current) setMore(false);
    });
  }

  return (
    <>
      <h1>Library</h1>
      <div className="page-stack">
      <section className="panel" aria-labelledby="filters-heading">
      <h2 id="filters-heading">Filters</h2>
      <div className="filters">
        <label>
          Search
          <input value={q} onChange={(event) => setQ(event.target.value)} />
        </label>
        <label>
          Tag
          <input value={tag} onChange={(event) => setTag(event.target.value)} />
        </label>
        <label>
          Sort
          <select value={sort} onChange={(event) => setSort(event.target.value)}>
            <option value="newest">Newest</option>
            <option value="oldest">Oldest</option>
            <option value="title">Title</option>
          </select>
        </label>
        <label>
          Show
          <select value={show} onChange={(event) => setShow(event.target.value)}>
            <option value="">All Library</option>
            <option value="photo">All Photos</option>
            <option value="video">All Videos</option>
            <option value="yes">Unique Names</option>
            <option value="no">Shared Slots</option>
          </select>
        </label>
      </div>
      </section>
      <div className="masonry">
        {photos.map((photo) => (
          <article className="tile" key={photo.id}>
            <Link to={`/editor/${photo.id}`}>
              {photo.thumb_url ? (
                <img src={photo.thumb_url} alt={photo.title || itemLabel(photo)} />
              ) : (
                <div className="tile-fallback">{photo.depth_status === "failed" ? "Depth Failed" : "Waiting"}</div>
              )}
              <p title={photo.title || itemLabel(photo)}>{photo.title || itemLabel(photo)}</p>
            </Link>
          </article>
        ))}
      </div>
      {loaded && photos.length === 0 && <p className="panel muted">{emptyLibrary(show)}</p>}
      {photos.length < total && (
        <div className="actions center">
          <button type="button" title="Show the next 30 photos." onClick={loadMore} disabled={more} aria-busy={more}>
            Load More
          </button>
        </div>
      )}
      </div>
    </>
  );
}
