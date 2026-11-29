"""
Application settings.

All values are read from the ".env" file in the project root (foodwise-backend/.env),
so no passwords are ever written in the Python code.
"""
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# foodwise-backend/  (two folders above this file: app/core/config.py)
BASE_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    # General
    app_name: str = "FoodWise API"
    app_version: str = "0.1.0"
    debug: bool = False

    # MySQL is supported for production. SQLite keeps the demo runnable out of
    # the box and can be replaced with DATABASE_URL in .env.
    database_url: str = "sqlite:///./foodwise.db"
    db_host: str = "localhost"
    db_port: int = 3306
    db_name: str = "foodwise_db"
    db_user: str = "foodwise"
    db_password: str = ""

    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
