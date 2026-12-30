from functools import lru_cache
import os
from pathlib import Path

from dotenv import load_dotenv
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


BACKEND_DIR = Path(__file__).resolve().parents[1]
os.environ.setdefault("COGNEE_ENV_FILE", str(BACKEND_DIR / ".env"))
load_dotenv(BACKEND_DIR / ".env", override=False)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    aws_bearer_token_bedrock: str | None = None
    aws_default_region: str = "us-east-1"
    bedrock_llm_model_id: str | None = None
    chat_max_output_tokens: int = Field(default=8192, gt=0)
    bedrock_embedding_model_id: str | None = None
    aws_endpoint_url_bedrock_runtime: str | None = None
    aws_access_key_id: str | None = None
    aws_secret_access_key: str | None = None
    aws_endpoint_url_s3: str | None = None
    s3_bucket: str | None = None


@lru_cache
def get_settings() -> Settings:
    return Settings()
