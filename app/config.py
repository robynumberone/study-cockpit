from functools import lru_cache
from zoneinfo import ZoneInfo

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Read from environment variables, see .env.example. Empty values count as not set."""

    model_config = SettingsConfigDict(extra="ignore", env_ignore_empty=True)

    database_url: str
    timezone: ZoneInfo = ZoneInfo("Europe/Vienna")
    demo: bool = False
    app_version: str = "dev"
    # Names under which the page may be opened, separated by commas.
    allowed_hosts: str = "localhost,127.0.0.1"

    sync_interval_seconds: float = Field(default=300, ge=30)
    notion_token: SecretStr | None = None
    notion_courses_id: str | None = None
    notion_deadlines_id: str | None = None
    notion_todos_id: str | None = None
    # Whoever knows this address can read the timetable, so treat it like a password.
    calendar_url: SecretStr | None = None
    # Events with one of these texts in their title are left out, separated by commas.
    timetable_hide: str = ""

    ntfy_url: str = "https://ntfy.sh"
    # Whoever knows the topic can read the reminders, so treat it like a password.
    ntfy_topic: SecretStr | None = None
    # Minutes before a lecture, 0 turns these reminders off.
    lecture_reminder_minutes: int = Field(default=45, ge=0)


@lru_cache
def get_settings() -> Settings:
    return Settings()
