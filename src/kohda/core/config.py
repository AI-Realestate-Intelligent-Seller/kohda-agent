"""Kohda's settings, read from the environment (KOHDA_*) or kohda/.env."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# kohda/ (holds agents/), whether run from the repo or from the Docker image.
HOME = Path(__file__).resolve().parents[3]  # the kohda/ project folder


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="KOHDA_", env_file=HOME / ".env", extra="ignore")

    # Shared with the Node backend: every request to Kohda must carry it (X-Kohda-Key).
    service_key: str = Field(default="", min_length=0)
    # The backend Kohda calls on the person's behalf, without the API prefix (e.g. https://api.example.com).
    # KOHDA_HUB_API_URL is the old name, still read.
    api_url: str = Field(default="http://localhost:4000", validation_alias=AliasChoices("KOHDA_API_URL", "KOHDA_HUB_API_URL"))
    # The agent folder: AGENT.md + skills/. Relative paths are inside kohda/.
    agent_dir: Path = Path("agents/spacematch")
    # Postgres for chats, the action log and usage (Supabase direct/session URL). Empty = in memory (dev and tests only).
    database_url: str = ""

    anthropic_api_key: str = ""
    model: str = "claude-opus-5-5"
    effort: Literal["low", "medium", "high"] = "medium"
    max_tokens: int = 16_000
    # Questions per person in a rolling 24 hours. 0 = no limit (local testing).
    daily_limit: int = 60
    # Model calls per question before Kohda stops and says so.
    max_steps: int = 12
    # Questions per conversation before a new one is needed (keeps the history, and the cost, bounded). 0 = no limit.
    max_questions: int = 30
    # Whether Kohda may search the web (Anthropic's web search, $10 per 1,000 searches; it must also be allowed in the
    # Claude Console). This and the two limits above apply until an admin saves Kohda's settings in the admin panel.
    web_search: bool = True
    # Whether Kohda may read whole web pages (Anthropic's web fetch: tokens only, no fee per page). Same as above.
    web_fetch: bool = True
    # Whether Kohda may run code in a short-lived Anthropic container (the sandbox: code execution, billed by container
    # time after the free hours) and hand the person the files it makes. Same as above.
    sandbox: bool = True
    # Swagger UI at /docs (and /openapi.json). Off unless KOHDA_DOCS=true. When on, only the app's admins get in: they
    # sign in with their app email and password, which Kohda checks with the app at these paths (api/docs.py).
    docs: bool = False
    docs_sign_in_path: str = "/api/v1/auth/sign-in/email"
    docs_session_path: str = "/api/v1/auth/get-session"
    docs_sign_out_path: str = "/api/v1/auth/sign-out"

    # Reading the code on GitHub (code/github.py): admins ask Kohda about the code. A read-only fine-grained token
    # (Contents: read) that can see these repositories. Empty = no code tools. Kohda only ever reads these repositories,
    # on github_branch, whatever else the token can see. KOHDA_GITHUB_REPOS: name=owner/repo, comma separated.
    github_token: str = ""
    github_repos: str = ("kohda=AI-Realestate-Intelligent-Seller/kohda-agent,"
                         "backend=AI-Realestate-Intelligent-Seller/hub-spacematch-backend,"
                         "frontend=AI-Realestate-Intelligent-Seller/hub-spacematch-frontend")
    github_branch: str = "main"
    github_api: str = "https://api.github.com"

    # Logs (core/trace.py). development: DEBUG, every step of a request with files, functions and parameters.
    # production: INFO, requests, Claude and app calls, and errors. KOHDA_LOG_LEVEL (DEBUG, INFO, WARNING…) overrides.
    env: Literal["development", "production"] = "production"
    log_level: str = ""

    @property
    def agent_path(self) -> Path:
        return self.agent_dir if self.agent_dir.is_absolute() else HOME / self.agent_dir


@lru_cache
def settings() -> Settings:
    return Settings()
