"""Application settings, loaded from the repo-root .env.

The .env is also exported into os.environ so that google-genai / ADK (which read
GOOGLE_GENAI_USE_VERTEXAI, GOOGLE_CLOUD_PROJECT, ... directly from the environment)
see the same configuration as FastAPI.
"""

from pathlib import Path

from dotenv import load_dotenv
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT_DIR / ".env"

load_dotenv(ENV_FILE, override=False)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILE, extra="ignore")

    database_url: str = "postgresql+psycopg://fieldops:fieldops@localhost:5432/fieldops"

    google_genai_use_vertexai: bool = True
    google_cloud_project: str = ""
    google_cloud_location: str = "global"
    gemini_live_location: str = "us-central1"

    gemini_model: str = "gemini-3.5-flash"
    gemini_live_model: str = "gemini-live-2.5-flash-native-audio"
    # Photo verification is a narrow judgement; LOW thinking keeps verdicts and cuts latency ~3x.
    vision_thinking_level: str = "LOW"
    vision_media_resolution: str = "MEDIA_RESOLUTION_MEDIUM"

    cors_origins: str = "http://localhost:5173"

    # USD per 1M tokens for the economics endpoint. Placeholder list rates: verify against
    # current Vertex AI pricing for the pinned models before quoting numbers.
    price_audio_in_per_m: float = 1.00
    price_text_in_per_m: float = 0.30
    price_output_per_m: float = 2.50

    @property
    def gemini_mode(self) -> str:
        return "vertex" if self.google_genai_use_vertexai else "api_key"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


settings = Settings()
