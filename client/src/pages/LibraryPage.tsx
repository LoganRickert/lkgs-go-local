import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api, type Photo } from "../api";
import { useStatus } from "../status";

const PAGE = 30;

export function LibraryPage() {
  const [photos, setPhotos] = useState<Photo[]>([]);
  const [total, setTotal] = useState(0);
  const [loaded, setLoaded] = useState(false);
  const [more, setMore] = useState(false);
  const [q, setQ] = useState("");
  const [tag, setTag] = useState("");
  const [sort, setSort] = useState("newest");
  const [unique, setUnique] = useState("");
  const generation = useRef(0);
  const setStatus = useStatus();

  useEffect(() => {
    const ticket = ++generation.current;
    const params = new URLSearchParams({ sort, q, tag, unique, limit: String(PAGE), offset: "0" });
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
  }, [q, tag, sort, unique, setStatus]);

  function loadMore() {
    const ticket = generation.current;
    const params = new URLSearchParams({ sort, q, tag, unique, limit: String(PAGE), offset: String(photos.length) });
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
          Unique Name
          <select value={unique} onChange={(event) => setUnique(event.target.value)}>
            <option value="">All Photos</option>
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
                <img src={photo.thumb_url} alt={photo.title || "Photo"} />
              ) : (
                <div className="tile-fallback">{photo.depth_status === "failed" ? "Depth Failed" : "Waiting"}</div>
              )}
              <p title={photo.title || "Photo"}>{photo.title || "Photo"}</p>
            </Link>
          </article>
        ))}
      </div>
      {loaded && photos.length === 0 && <p className="panel muted">No Photos</p>}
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
