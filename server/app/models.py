"""SQLite tables for devices, the library, playlists, and the job queue."""

from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Device(Base):
    __tablename__ = "devices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    serial: Mapped[str | None] = mapped_column(String(128), unique=True, nullable=True)
    ip: Mapped[str] = mapped_column(String(64), index=True)
    label: Mapped[str | None] = mapped_column(String(200), nullable=True)
    manual: Mapped[bool] = mapped_column(Boolean, default=False)
    online: Mapped[bool] = mapped_column(Boolean, default=False)
    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_offline_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_playlist_id: Mapped[int | None] = mapped_column(ForeignKey("playlists.id"), nullable=True)
    orientation: Mapped[str] = mapped_column(String(16), default="normal")
    solo_photo_id: Mapped[int | None] = mapped_column(ForeignKey("photos.id"), nullable=True)
    last_diagnostics_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    diagnostics_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    discovery_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    calibration_json: Mapped[str | None] = mapped_column(Text, nullable=True)

    activities: Mapped[list["Activity"]] = relationship(back_populates="device")


class Photo(Base):
    __tablename__ = "photos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(300), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    tags: Mapped[str] = mapped_column(Text, default="")
    media_type: Mapped[str] = mapped_column(String(16), default="photo")
    source_sha256: Mapped[str] = mapped_column(String(64), index=True, default="")
    settings_hash: Mapped[str] = mapped_column(String(64), index=True, default="")
    source_path: Mapped[str] = mapped_column(Text, default="")
    portrait_path: Mapped[str] = mapped_column(Text, default="")
    depth_path: Mapped[str] = mapped_column(Text, default="")
    thumb_path: Mapped[str] = mapped_column(Text, default="")
    quilt_path: Mapped[str] = mapped_column(Text, default="")
    sidecar_path: Mapped[str] = mapped_column(Text, default="")
    unique_on_device: Mapped[bool] = mapped_column(Boolean, default=False)
    device_basename: Mapped[str | None] = mapped_column(String(180), nullable=True)
    fit_mode: Mapped[str] = mapped_column(String(16), default="cover")
    pan_x: Mapped[float] = mapped_column(Float, default=0.0)
    pan_y: Mapped[float] = mapped_column(Float, default=0.0)
    zoom: Mapped[float] = mapped_column(Float, default=1.0)
    focus: Mapped[float] = mapped_column(Float, default=0.5)
    auto_focus: Mapped[bool] = mapped_column(Boolean, default=False)
    brightness: Mapped[float] = mapped_column(Float, default=0.0)
    contrast: Mapped[float] = mapped_column(Float, default=0.0)
    saturation: Mapped[float] = mapped_column(Float, default=0.0)
    warmth: Mapped[float] = mapped_column(Float, default=0.0)
    tint: Mapped[float] = mapped_column(Float, default=0.0)
    hue: Mapped[float] = mapped_column(Float, default=0.0)
    depth_scale: Mapped[float] = mapped_column(Float, default=75.0)
    depth_ease: Mapped[float] = mapped_column(Float, default=0.0)
    depth_edge: Mapped[str] = mapped_column(String(16), default="")
    stereo_pack: Mapped[str] = mapped_column(String(8), default="")
    stereo_eye: Mapped[str] = mapped_column(String(8), default="")
    depth_source: Mapped[str] = mapped_column(String(8), default="")
    depth_model: Mapped[str] = mapped_column(String(16), default="")
    depth_interpolate: Mapped[bool] = mapped_column(Boolean, default=False)
    depth_stride: Mapped[int] = mapped_column(Integer, default=6)
    suggested_depth_scale: Mapped[float] = mapped_column(Float, default=75.0)
    output_format: Mapped[str | None] = mapped_column(String(8), nullable=True)
    image_width: Mapped[int] = mapped_column(Integer, default=0)
    image_height: Mapped[int] = mapped_column(Integer, default=0)
    depth_status: Mapped[str] = mapped_column(String(16), default="queued")
    clip_start: Mapped[float] = mapped_column(Float, default=0.0)
    clip_end: Mapped[float] = mapped_column(Float, default=0.0)
    source_duration: Mapped[float] = mapped_column(Float, default=0.0)
    video_rotation: Mapped[int] = mapped_column(Integer, default=0)
    view_roll: Mapped[float] = mapped_column(Float, default=0.0)
    keyframes_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    keyframe_interval: Mapped[float] = mapped_column(Float, default=1.0)
    audio_gain_db: Mapped[float] = mapped_column(Float, default=-25.0)
    video_frame: Mapped[int] = mapped_column(Integer, default=0)
    video_status: Mapped[str] = mapped_column(String(16), default="")
    saved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    rendered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    layers: Mapped[list["Layer"]] = relationship(
        back_populates="photo",
        cascade="all, delete-orphan",
        order_by="Layer.sort_order",
    )
    keyframes: Mapped[list["Keyframe"]] = relationship(
        back_populates="photo",
        cascade="all, delete-orphan",
        order_by="Keyframe.time_ms",
    )
    depth_regions: Mapped[list["DepthRegion"]] = relationship(
        back_populates="photo",
        cascade="all, delete-orphan",
        order_by="DepthRegion.sort_order",
    )


def stereo_values(pack: str | None, eye: str | None) -> tuple[str, str]:
    """Left Right or Top Down, and which eye comes first. Both empty means a normal photo."""

    layout = pack or ""
    order = eye or ""
    if layout == "" and order == "":
        return "", ""
    if layout not in {"lr", "tb"} or order not in {"lr", "rl"}:
        raise ValueError("Stereo layout must be Left Right or Top Down, and the first eye must be Left or Right")
    return layout, order


class Layer(Base):
    __tablename__ = "layers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    photo_id: Mapped[int] = mapped_column(ForeignKey("photos.id", ondelete="CASCADE"), index=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    kind: Mapped[str] = mapped_column(String(16), default="rect")
    text: Mapped[str] = mapped_column(Text, default="")
    color: Mapped[str] = mapped_column(String(16), default="#000000")
    opacity: Mapped[float] = mapped_column(Float, default=1.0)
    x: Mapped[float] = mapped_column(Float, default=0.1)
    y: Mapped[float] = mapped_column(Float, default=0.1)
    w: Mapped[float] = mapped_column(Float, default=0.4)
    h: Mapped[float] = mapped_column(Float, default=0.2)
    font_size: Mapped[float] = mapped_column(Float, default=0.08)
    font: Mapped[str] = mapped_column(String(32), default="dejavu-sans")
    bold: Mapped[bool] = mapped_column(Boolean, default=False)
    italic: Mapped[bool] = mapped_column(Boolean, default=False)
    align: Mapped[str] = mapped_column(String(16), default="left")
    valign: Mapped[str] = mapped_column(String(16), default="top")
    radius: Mapped[float] = mapped_column(Float, default=0.0)
    rotation: Mapped[float] = mapped_column(Float, default=0.0)
    asset: Mapped[str] = mapped_column(String(64), default="")
    fit: Mapped[str] = mapped_column(String(8), default="")
    depth: Mapped[float] = mapped_column(Float, default=1.0)
    thickness: Mapped[float] = mapped_column(Float, default=0.0)
    blend: Mapped[bool] = mapped_column(Boolean, default=False)
    sliced: Mapped[bool] = mapped_column(Boolean, default=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)

    photo: Mapped[Photo] = relationship(back_populates="layers")


class DepthRegion(Base):
    """A rectangle that overrides focus, depth, and depth ease. Later rows win overlaps.

    The full frame is not a row. It is the photo's own focus, depth scale, and depth ease.
    """

    __tablename__ = "depth_regions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    photo_id: Mapped[int] = mapped_column(ForeignKey("photos.id", ondelete="CASCADE"), index=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    x: Mapped[float] = mapped_column(Float, default=0.25)
    y: Mapped[float] = mapped_column(Float, default=0.25)
    w: Mapped[float] = mapped_column(Float, default=0.5)
    h: Mapped[float] = mapped_column(Float, default=0.5)
    focus: Mapped[float] = mapped_column(Float, default=0.5)
    depth_scale: Mapped[float] = mapped_column(Float, default=75.0)
    depth_ease: Mapped[float] = mapped_column(Float, default=0.0)
    own_depth: Mapped[bool] = mapped_column(Boolean, default=False)
    local_depth: Mapped[bool] = mapped_column(Boolean, default=False)

    photo: Mapped[Photo] = relationship(back_populates="depth_regions")


class Keyframe(Base):
    """One edited step on a video. Time is seconds from the start of the source file."""

    __tablename__ = "keyframes"
    __table_args__ = (UniqueConstraint("photo_id", "time_ms"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    photo_id: Mapped[int] = mapped_column(ForeignKey("photos.id", ondelete="CASCADE"), index=True)
    time_ms: Mapped[int] = mapped_column(Integer, default=0)
    time: Mapped[float] = mapped_column(Float, default=0.0)
    framing_json: Mapped[str] = mapped_column(Text, default="{}")
    layers_json: Mapped[str] = mapped_column(Text, default="{}")
    regions_json: Mapped[str] = mapped_column(Text, default="{}")

    photo: Mapped[Photo] = relationship(back_populates="keyframes")


class Playlist(Base):
    __tablename__ = "playlists"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(300), default="Playlist")
    duration_ms: Mapped[int] = mapped_column(Integer, default=10000)
    transition: Mapped[str] = mapped_column(String(32), default="HardCut")
    transition_duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    items: Mapped[list["PlaylistItem"]] = relationship(
        back_populates="playlist",
        cascade="all, delete-orphan",
        order_by="PlaylistItem.position",
    )


class PlaylistItem(Base):
    __tablename__ = "playlist_items"
    __table_args__ = (UniqueConstraint("playlist_id", "position"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    playlist_id: Mapped[int] = mapped_column(ForeignKey("playlists.id", ondelete="CASCADE"), index=True)
    photo_id: Mapped[int] = mapped_column(ForeignKey("photos.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    transition: Mapped[str | None] = mapped_column(String(32), nullable=True)
    transition_duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)

    playlist: Mapped[Playlist] = relationship(back_populates="items")
    photo: Mapped[Photo] = relationship()


class DeviceFile(Base):
    __tablename__ = "device_files"
    __table_args__ = (UniqueConstraint("device_id", "basename"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    device_id: Mapped[int] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"), index=True)
    photo_id: Mapped[int | None] = mapped_column(ForeignKey("photos.id", ondelete="SET NULL"), nullable=True)
    basename: Mapped[str] = mapped_column(String(180))
    settings_hash: Mapped[str] = mapped_column(String(64), default="")
    uploaded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(16), index=True)
    status: Mapped[str] = mapped_column(String(16), default="queued", index=True)
    photo_id: Mapped[int | None] = mapped_column(ForeignKey("photos.id", ondelete="CASCADE"), nullable=True)
    playlist_id: Mapped[int | None] = mapped_column(ForeignKey("playlists.id", ondelete="SET NULL"), nullable=True)
    device_id: Mapped[int | None] = mapped_column(ForeignKey("devices.id", ondelete="SET NULL"), nullable=True)
    message: Mapped[str] = mapped_column(Text, default="")
    error: Mapped[str] = mapped_column(Text, default="")
    force: Mapped[bool] = mapped_column(Boolean, default=False)
    skip_deck: Mapped[bool] = mapped_column(Boolean, default=False)
    deck_only: Mapped[bool] = mapped_column(Boolean, default=False)
    shuffle: Mapped[bool] = mapped_column(Boolean, default=False)
    as_photo: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Setting(Base):
    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")


class Activity(Base):
    __tablename__ = "activity"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    device_id: Mapped[int | None] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    kind: Mapped[str] = mapped_column(String(32), default="note")
    payload: Mapped[str] = mapped_column(Text, default="{}")

    device: Mapped[Device | None] = relationship(back_populates="activities")
