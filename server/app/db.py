"""SQLite session factory."""

from collections.abc import Iterator

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import NullPool

from app.config import Settings


class Base(DeclarativeBase):
    pass


def make_engine(settings: Settings):
    settings.ensure_dirs()
    engine = create_engine(
        f"sqlite:///{settings.database_path}",
        connect_args={"check_same_thread": False, "timeout": 30},
        poolclass=NullPool,
    )

    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(connection, _record) -> None:
        cursor = connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.close()

    return engine


def make_session_factory(settings: Settings) -> sessionmaker[Session]:
    engine = make_engine(settings)
    from app import models

    Base.metadata.create_all(engine)
    _ensure_columns(engine)
    _ = models
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def _ensure_columns(engine) -> None:
    with engine.begin() as connection:
        rows = connection.exec_driver_sql("PRAGMA table_info(devices)").fetchall()
        names = {row[1] for row in rows}
        if rows and "solo_photo_id" not in names:
            connection.exec_driver_sql("ALTER TABLE devices ADD COLUMN solo_photo_id INTEGER")
        if rows and "orientation" not in names:
            connection.exec_driver_sql(
                "ALTER TABLE devices ADD COLUMN orientation VARCHAR(16) NOT NULL DEFAULT 'normal'"
            )
        if rows and "calibration_json" not in names:
            connection.exec_driver_sql("ALTER TABLE devices ADD COLUMN calibration_json TEXT")
        job_rows = connection.exec_driver_sql("PRAGMA table_info(jobs)").fetchall()
        job_names = {row[1] for row in job_rows}
        if job_rows and "skip_deck" not in job_names:
            connection.exec_driver_sql("ALTER TABLE jobs ADD COLUMN skip_deck BOOLEAN NOT NULL DEFAULT 0")
        if job_rows and "deck_only" not in job_names:
            connection.exec_driver_sql("ALTER TABLE jobs ADD COLUMN deck_only BOOLEAN NOT NULL DEFAULT 0")
        if job_rows and "shuffle" not in job_names:
            connection.exec_driver_sql("ALTER TABLE jobs ADD COLUMN shuffle BOOLEAN NOT NULL DEFAULT 0")
        if job_rows and "as_photo" not in job_names:
            connection.exec_driver_sql("ALTER TABLE jobs ADD COLUMN as_photo BOOLEAN NOT NULL DEFAULT 0")
        layer_rows = connection.exec_driver_sql("PRAGMA table_info(layers)").fetchall()
        layer_names = {row[1] for row in layer_rows}
        if layer_rows and "bold" not in layer_names:
            connection.exec_driver_sql("ALTER TABLE layers ADD COLUMN bold BOOLEAN NOT NULL DEFAULT 0")
        if layer_rows and "italic" not in layer_names:
            connection.exec_driver_sql("ALTER TABLE layers ADD COLUMN italic BOOLEAN NOT NULL DEFAULT 0")
        if layer_rows and "align" not in layer_names:
            connection.exec_driver_sql("ALTER TABLE layers ADD COLUMN align VARCHAR(16) NOT NULL DEFAULT 'left'")
        if layer_rows and "valign" not in layer_names:
            connection.exec_driver_sql("ALTER TABLE layers ADD COLUMN valign VARCHAR(16) NOT NULL DEFAULT 'top'")
        if layer_rows and "radius" not in layer_names:
            connection.exec_driver_sql("ALTER TABLE layers ADD COLUMN radius FLOAT NOT NULL DEFAULT 0")
        if layer_rows and "font" not in layer_names:
            connection.exec_driver_sql("ALTER TABLE layers ADD COLUMN font VARCHAR(32) NOT NULL DEFAULT 'dejavu-sans'")
        if layer_rows and "sliced" not in layer_names:
            connection.exec_driver_sql("ALTER TABLE layers ADD COLUMN sliced BOOLEAN NOT NULL DEFAULT 0")
        if layer_rows and "rotation" not in layer_names:
            connection.exec_driver_sql("ALTER TABLE layers ADD COLUMN rotation FLOAT NOT NULL DEFAULT 0")
        if layer_rows and "asset" not in layer_names:
            connection.exec_driver_sql("ALTER TABLE layers ADD COLUMN asset VARCHAR(64) NOT NULL DEFAULT ''")
        if layer_rows and "fit" not in layer_names:
            connection.exec_driver_sql("ALTER TABLE layers ADD COLUMN fit VARCHAR(8) NOT NULL DEFAULT ''")
        if layer_rows and "thickness" not in layer_names:
            connection.exec_driver_sql("ALTER TABLE layers ADD COLUMN thickness FLOAT NOT NULL DEFAULT 0")
        photo_rows = connection.exec_driver_sql("PRAGMA table_info(photos)").fetchall()
        photo_names = {row[1] for row in photo_rows}
        for column in ("brightness", "contrast", "saturation", "warmth", "tint", "hue"):
            if photo_rows and column not in photo_names:
                connection.exec_driver_sql(f"ALTER TABLE photos ADD COLUMN {column} FLOAT NOT NULL DEFAULT 0")
        if photo_rows and "clip_start" not in photo_names:
            connection.exec_driver_sql("ALTER TABLE photos ADD COLUMN clip_start FLOAT NOT NULL DEFAULT 0")
        if photo_rows and "clip_end" not in photo_names:
            connection.exec_driver_sql("ALTER TABLE photos ADD COLUMN clip_end FLOAT NOT NULL DEFAULT 0")
        if photo_rows and "source_duration" not in photo_names:
            connection.exec_driver_sql("ALTER TABLE photos ADD COLUMN source_duration FLOAT NOT NULL DEFAULT 0")
        if photo_rows and "video_rotation" not in photo_names:
            connection.exec_driver_sql("ALTER TABLE photos ADD COLUMN video_rotation INTEGER NOT NULL DEFAULT 0")
        if photo_rows and "view_roll" not in photo_names:
            connection.exec_driver_sql("ALTER TABLE photos ADD COLUMN view_roll FLOAT NOT NULL DEFAULT 0")
        if photo_rows and "video_frame" not in photo_names:
            connection.exec_driver_sql("ALTER TABLE photos ADD COLUMN video_frame INTEGER NOT NULL DEFAULT 0")
        if photo_rows and "video_status" not in photo_names:
            connection.exec_driver_sql("ALTER TABLE photos ADD COLUMN video_status VARCHAR(16) NOT NULL DEFAULT ''")
        if photo_rows and "audio_gain_db" not in photo_names:
            connection.exec_driver_sql("ALTER TABLE photos ADD COLUMN audio_gain_db FLOAT NOT NULL DEFAULT -25")
        if photo_rows and "depth_ease" not in photo_names:
            connection.exec_driver_sql("ALTER TABLE photos ADD COLUMN depth_ease FLOAT NOT NULL DEFAULT 0")
        if photo_rows and "keyframes_enabled" not in photo_names:
            connection.exec_driver_sql("ALTER TABLE photos ADD COLUMN keyframes_enabled BOOLEAN NOT NULL DEFAULT 0")
        if photo_rows and "keyframe_interval" not in photo_names:
            connection.exec_driver_sql("ALTER TABLE photos ADD COLUMN keyframe_interval FLOAT NOT NULL DEFAULT 1")
        if photo_rows and "depth_edge" not in photo_names:
            connection.exec_driver_sql("ALTER TABLE photos ADD COLUMN depth_edge VARCHAR(16) NOT NULL DEFAULT ''")
        if photo_rows and "stereo_pack" not in photo_names:
            connection.exec_driver_sql("ALTER TABLE photos ADD COLUMN stereo_pack VARCHAR(8) NOT NULL DEFAULT ''")
        if photo_rows and "stereo_eye" not in photo_names:
            connection.exec_driver_sql("ALTER TABLE photos ADD COLUMN stereo_eye VARCHAR(8) NOT NULL DEFAULT ''")
        if photo_rows and "depth_source" not in photo_names:
            connection.exec_driver_sql("ALTER TABLE photos ADD COLUMN depth_source VARCHAR(8) NOT NULL DEFAULT ''")
        if photo_rows and "depth_model" not in photo_names:
            connection.exec_driver_sql("ALTER TABLE photos ADD COLUMN depth_model VARCHAR(16) NOT NULL DEFAULT ''")
        if photo_rows and "depth_interpolate" not in photo_names:
            connection.exec_driver_sql("ALTER TABLE photos ADD COLUMN depth_interpolate BOOLEAN NOT NULL DEFAULT 1")
        if photo_rows and "depth_stride" not in photo_names:
            connection.exec_driver_sql("ALTER TABLE photos ADD COLUMN depth_stride INTEGER NOT NULL DEFAULT 12")
        if photo_rows and "saved_at" not in photo_names:
            connection.exec_driver_sql("ALTER TABLE photos ADD COLUMN saved_at DATETIME")
            connection.exec_driver_sql("UPDATE photos SET saved_at = updated_at WHERE saved_at IS NULL")
        keyframe_rows = connection.exec_driver_sql("PRAGMA table_info(keyframes)").fetchall()
        keyframe_names = {row[1] for row in keyframe_rows}
        if keyframe_rows and "regions_json" not in keyframe_names:
            connection.exec_driver_sql("ALTER TABLE keyframes ADD COLUMN regions_json TEXT NOT NULL DEFAULT '{}'")
        region_rows = connection.exec_driver_sql("PRAGMA table_info(depth_regions)").fetchall()
        region_names = {row[1] for row in region_rows}
        if region_rows and "own_depth" not in region_names:
            connection.exec_driver_sql("ALTER TABLE depth_regions ADD COLUMN own_depth BOOLEAN NOT NULL DEFAULT 0")
        if region_rows and "local_depth" not in region_names:
            connection.exec_driver_sql("ALTER TABLE depth_regions ADD COLUMN local_depth BOOLEAN NOT NULL DEFAULT 0")
        if photo_rows and "auto_focus" not in photo_names:
            connection.exec_driver_sql("ALTER TABLE photos ADD COLUMN auto_focus BOOLEAN NOT NULL DEFAULT 0")
        if photo_rows and "rendered_at" not in photo_names:
            connection.exec_driver_sql("ALTER TABLE photos ADD COLUMN rendered_at DATETIME")
            connection.exec_driver_sql(
                "UPDATE photos SET rendered_at = ("
                "SELECT finished_at FROM jobs WHERE jobs.photo_id = photos.id "
                "AND jobs.kind = 'video' AND jobs.status = 'done' "
                "ORDER BY finished_at DESC LIMIT 1"
                ") WHERE media_type = 'video' AND quilt_path IS NOT NULL AND quilt_path != ''"
            )


def session_scope(factory: sessionmaker[Session]) -> Iterator[Session]:
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
