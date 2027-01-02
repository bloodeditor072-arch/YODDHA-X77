import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from yoddha.errors import PipelineError


def _required(name: str, values: dict[str, str]) -> str:
    value = values.get(name, "").strip()
    if not value:
        raise PipelineError(f"Required environment variable {name} is not set")
    return value


@dataclass(frozen=True)
class Settings:
    openai_base_url: str
    openai_api_key: str = field(repr=False)
    openai_model: str
    pexels_api_key: str = field(repr=False)
    image_provider: str
    image_api_url: str
    image_fallback: str
    video_provider: str
    video_api_token: str = field(repr=False)
    video_model_version: str
    video_api_url: str
    youtube_client_secrets: Path
    youtube_token: Path
    youtube_channel_id: str
    youtube_privacy_status: str
    categories: tuple[str, ...]
    output_directory: Path
    state_directory: Path
    ffmpeg: str
    ffprobe: str
    dry_run: bool
    shutter_bin: str = "shutter"
    shutter_model: str = "wan2.1-t2v-1.3b-8bit"
    story_provider: str = "api"

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None, dry_run: bool = False) -> "Settings":
        values = dict(os.environ if env is None else env)

        if env is None:
            env_file = Path(".env")
            if env_file.is_file():
                for raw_line in env_file.read_text(encoding="utf-8").splitlines():
                    line = raw_line.strip()
                    if not line or line.startswith("#"):
                        continue
                    if line.startswith("export "):
                        line = line[7:].strip()
                    if "=" not in line:
                        continue
                    key, value = line.split("=", 1)
                    key = key.strip()
                    value = value.strip()
                    if value.startswith(("'", '"')) and value.endswith(("'", '"')):
                        value = value[1:-1]
                    if key:
                        values.setdefault(key, value)
        categories = tuple(
            item.strip()
            for item in values.get(
                "STORY_CATEGORIES",
                "दुःखद भावनात्मक पारिवारिक कथा,आमा-बच्चाको माया,गरिबी र संघर्ष,बिछोड र पुनर्मिलन,त्याग र बलिदान",
            ).split(",")
            if item.strip()
        )
        return cls(
            openai_base_url=values.get("OPENAI_BASE_URL") or ("https" + "://" + "api.openai.com" + "/v1"),
            openai_api_key=values.get("OPENAI_API_KEY", ""),
            openai_model=values.get("OPENAI_MODEL") or "gpt-4o-mini",
            pexels_api_key=values.get("PEXELS_API_KEY", ""),
            image_provider=values.get("IMAGE_PROVIDER", "none").strip().lower(),
            image_api_url=values.get("IMAGE_API_URL", "http://127.0.0.1:7860").strip(),
            image_fallback=values.get("IMAGE_FALLBACK", "none").strip().lower(),
            video_provider=values.get("VIDEO_PROVIDER", "none").strip().lower(),
            video_api_token=values.get("VIDEO_API_TOKEN", ""),
            video_model_version=values.get("VIDEO_MODEL_VERSION", ""),
            video_api_url=values.get("VIDEO_API_URL", "https://api.replicate.com/v1").strip(),
            youtube_client_secrets=Path(values.get("YOUTUBE_CLIENT_SECRETS", ".credentials/client_secrets.json")),
            youtube_token=Path(values.get("YOUTUBE_TOKEN", ".credentials/youtube-token.json")),
            youtube_channel_id=values.get("YOUTUBE_CHANNEL_ID", "").strip(),
            youtube_privacy_status=values.get("YOUTUBE_PRIVACY_STATUS") or "private",
            categories=categories,
            output_directory=Path(values.get("OUTPUT_DIRECTORY", "artifacts")),
            state_directory=Path(values.get("STATE_DIRECTORY", ".state")),
            ffmpeg=values.get("FFMPEG", "ffmpeg"),
            ffprobe=values.get("FFPROBE", "ffprobe"),
            dry_run=dry_run,
            shutter_bin=values.get("SHUTTER_BIN", "shutter").strip() or "shutter",
            shutter_model=values.get("SHUTTER_MODEL", "wan2.1-t2v-1.3b-8bit").strip() or "wan2.1-t2v-1.3b-8bit",
            story_provider=values.get("STORY_PROVIDER", "api").strip().lower() or "api",
        )

    def require_production_credentials(self) -> None:
        if self.dry_run:
            return
        endpoint = urlsplit(self.openai_base_url)
        local_http = endpoint.scheme == "http" and endpoint.hostname in {
            "localhost",
            "127.0.0.1",
            "::1",
        }
        if (
            (endpoint.scheme != "https" and not local_http)
            or not endpoint.hostname
            or endpoint.username
            or endpoint.password
            or endpoint.query
            or endpoint.fragment
        ):
            raise PipelineError(
                "OPENAI_BASE_URL must use HTTPS without embedded credentials "
                "(HTTP is allowed only for loopback development endpoints)"
            )
