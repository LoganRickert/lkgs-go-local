"""Paths and process settings. Library options live in the database."""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="LKGS_")

    data_dir: Path = Path("data")
    static_dir: Path | None = None
    host: str = "0.0.0.0"
    port: int = 8000
    disable_scan: bool = False
    disable_worker: bool = False
    ffmpeg: str = "ffmpeg"
    ffprobe: str = "ffprobe"
    defom_dir: Path | None = None
    godepth_dir: Path | None = None

    @property
    def database_path(self) -> Path:
        return self.data_dir / "lkgs.sqlite3"

    @property
    def library_dir(self) -> Path:
        return self.data_dir / "library"

    @property
    def publish_dir(self) -> Path:
        return self.data_dir / "publish"

    @property
    def model_dir(self) -> Path:
        return self.data_dir / "models"

    def ensure_dirs(self) -> None:
        for path in (self.data_dir, self.library_dir, self.publish_dir, self.model_dir):
            path.mkdir(parents=True, exist_ok=True)


def get_settings() -> Settings:
    return Settings()
