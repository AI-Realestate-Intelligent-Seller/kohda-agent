"""Kohda's settings, read from the environment (KOHDA_*) or an env file: kohda/.env, or the one KOHDA_ENV_FILE names
(standalone Kohda uses kohda/.env.cloud: `uv run kohda-cloud …` picks it by itself)."""

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# kohda/ (holds agents/), whether run from the repo or from the Docker image.
HOME = Path(__file__).resolve().parents[3]  # the kohda/ project folder


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="KOHDA_", env_file=HOME / ".env", extra="ignore")

    @field_validator("*", mode="before")
    @classmethod
    def _as_pasted(cls, value):
        """A host's settings page (Render) keeps the quotes and spaces around a pasted value; an env file drops them."""
        if not isinstance(value, str):
            return value
        value = value.strip()
        return value[1:-1] if len(value) > 1 and value[0] == value[-1] and value[0] in "\"'" else value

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
    max_steps: int = 100  # model calls for one question: a guard against going in circles, not a size limit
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

    # hub: Kohda behind one app's backend, which vouches for each person (X-Kohda-Key + X-Kohda-User), as today.
    # cloud: standalone Kohda (cloud/): its own sign-in, workspaces and web app (web/). Plan: docs/standalone-kohda-plan.md.
    mode: Literal["hub", "cloud"] = "hub"
    # cloud only. Kohda's own public address (sign-in callbacks are built on it), and the web app's (CORS, and where
    # people land after signing in). Same parent domain in production (api.x / app.x) so the session cookie works.
    public_url: str = "http://localhost:8000"
    web_url: str = "http://localhost:5174"
    web_dir: str = ""  # cloud only: the built web app (web/dist), served from this address too (cloud/web.py). Empty = not here.
    # cloud only. Lets our own app connect from its server, with no approval page (cloud/routes/apps.py): the key it
    # sends (openssl rand -hex 32). Its workspace is made for it. Empty = off.
    app_connect_key: str = ""
    # cloud only. Signs the short-lived sign-in state. Generate: openssl rand -hex 32. Required in cloud mode.
    session_secret: str = ""
    session_days: int = 30
    # cloud only. The session cookie: Secure is on unless public_url is plain http (local). Domain empty = this host.
    cookie_domain: str = ""
    # cloud only. Sign-in with Google (OAuth client, web application; scopes: openid email profile) and with GitHub
    # (OAuth app; scopes: read:user user:email). Callbacks: {public_url}/auth/google/callback and …/auth/github/callback.
    google_client_id: str = ""
    google_client_secret: str = ""
    github_client_id: str = ""
    github_client_secret: str = ""
    # cloud only. Voice (cloud/voice.py): Gemini writes out what was said (the mic and voice chat; models tried in order),
    # ElevenLabs reads answers aloud. Either missing: the web app falls back to the browser's own speech.
    gemini_api_key: str = ""
    gemini_transcribe_models: str = "gemini-flash-lite-latest,gemini-flash-latest"
    elevenlabs_api_key: str = ""
    elevenlabs_voice_id: str = "JBFqnCBsd6RMkjVDRZzb"
    elevenlabs_tts_model: str = "eleven_flash_v2_5"
    # Speaks what the fast model can't (Urdu and other scripts it lacks): voice.tts_model_for.
    elevenlabs_wide_tts_model: str = "eleven_v3"
    # Per person, per hour, so one member can't run up the keys' bill.
    voice_hourly_limit: int = 150

    # Making and editing images (cloud mode: the make_image tool, attachments/image_maker.py), like the Hub's
    # /assistant/images: OpenAI first, Gemini as the backup when OpenAI can't (never after a refusal).
    image_providers: str = "openai,gemini"
    openai_api_key: str = ""
    openai_image_models: str = "gpt-image-2"
    openai_image_quality: Literal["low", "medium", "high", "auto"] = "medium"
    gemini_image_models: str = "gemini-2.5-flash-image,gemini-3-pro-image-preview"

    # Email (cloud mode): workspace invites. The same Hostinger SMTP the Hub uses. off: nothing is sent, the
    # invite link is only logged (and returned to the inviter), so local runs need no mailbox.
    mail_mode: Literal["off", "live"] = "off"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_ssl: bool = False  # True for port 465; False uses STARTTLS
    smtp_user: str = ""
    smtp_password: str = ""
    mail_from: str = "Kohda <no-reply@example.com>"

    # Connected accounts (cloud mode, Phase 2). Encrypts their tokens in the database (pgcrypto). Empty: connecting is off.
    # openssl rand -hex 32. Changing it makes every saved connection unreadable (people connect again).
    token_key: str = ""
    # More connected apps (standalone Kohda). Follow Up Boss and Lofty: each person pastes their own API key.
    lofty_api_url: str = "https://api.lofty.com"
    # dotloop: an OAuth app at dotloop (redirect URI {public_url}/auth/dotloop/callback); empty = dotloop is off.
    dotloop_client_id: str = ""
    dotloop_client_secret: str = ""
    # Supabase: an OAuth app in a Supabase organization's settings (redirect URI {public_url}/auth/supabase/callback; scopes
    # Database read and write, Projects read). For onboarded apps with no server of their own; empty = off.
    supabase_client_id: str = ""
    supabase_client_secret: str = ""
    # Slack (cloud mode, Phase 6): one Slack app for the bot and for each person's own Slack connection.
    # In the Slack app: Event Subscriptions {public_url}/slack/events, Interactivity {public_url}/slack/actions,
    # OAuth redirect URL {public_url}/auth/slack/callback (or slack_redirect_uri). Empty client id = Slack is off.
    slack_client_id: str = ""
    slack_client_secret: str = ""
    slack_signing_secret: str = ""
    slack_redirect_uri: str = ""
    # Optional: a bot token set by hand (no "Add to Slack"), and the Kohda workspace (wsp_…) it answers for.
    slack_bot_token: str = ""
    slack_bot_workspace: str = ""
    # Microsoft (Outlook Mail, Outlook Calendar, OneDrive): one app registration in Microsoft Entra (Azure), for
    # personal and work/school accounts. Redirect URI {public_url}/auth/microsoft/callback (or microsoft_redirect_uri).
    # Empty client id or secret = the Microsoft apps show as not set up. MICROSOFT_* is read too.
    microsoft_client_id: str = Field(default="", validation_alias=AliasChoices("KOHDA_MICROSOFT_CLIENT_ID", "MICROSOFT_CLIENT_ID"))
    microsoft_client_secret: str = Field(default="", validation_alias=AliasChoices("KOHDA_MICROSOFT_CLIENT_SECRET",
                                                                                  "MICROSOFT_CLIENT_SECRET"))
    microsoft_redirect_uri: str = Field(default="", validation_alias=AliasChoices("KOHDA_MICROSOFT_REDIRECT_URI",
                                                                                 "MICROSOFT_REDIRECT_URI"))
    # "common": personal and work/school accounts. A tenant id (or "organizations") limits who can connect.
    microsoft_tenant: str = Field(default="common", validation_alias=AliasChoices("KOHDA_MICROSOFT_TENANT", "MICROSOFT_TENANT"))

    # Onboarding a repo (cloud mode, Phase 3: projects/). A repo of any size is read: 0 = no limit on what a run
    # downloads and unpacks. What is kept for search has a limit. No spending limit (each run shows what it cost).
    onboard_archive_mb: int = 0  # the downloaded archive (0 = no limit)
    onboard_max_entries: int = 0  # files and folders in it (0 = no limit)
    onboard_unpacked_mb: int = 0  # everything unpacked (0 = no limit)
    onboard_file_kb: int = 1_000  # one text file kept (bigger ones are skipped)
    onboard_index_mb: int = 25  # text kept and indexed per project
    onboard_workspace_mb: int = 100  # per workspace, all projects together
    onboard_concurrency: int = 2  # runs at the same time in this Kohda
    onboard_read_parts: int = 8  # parts of the repo Claude reads (each up to onboard_part_chars)
    onboard_part_chars: int = 120_000
    onboard_max_tokens: int = 32_000  # Claude's answer size for the profile
    onboard_parallel: int = 8  # parts read at the same time (lower it if Anthropic's rate limits are hit)
    # Coding desk (standalone Phase 4): Anthropic Managed Agents. `uv run kohda-cloud coding-setup` makes both ids.
    coding_agent_id: str = ""
    coding_environment_id: str = ""
    coding_model: str = "claude-opus-5-5"
    # What the AI costs in USD per million tokens, by model: each coding task's cost is worked out from it. A model not
    # listed costs what Anthropic reports for its session. Change it with KOHDA_MODEL_PRICES (the same shape, as JSON).
    model_prices: dict[str, dict[str, float]] = {
        "claude-opus-5-5": {"input": 5.0, "output": 25.0, "cache_read": 0.5, "cache_write": 6.25},
        "claude-opus-4-5": {"input": 5.0, "output": 25.0, "cache_read": 0.5, "cache_write": 6.25},
        "claude-opus-4-1": {"input": 15.0, "output": 75.0, "cache_read": 1.5, "cache_write": 18.75},
        "claude-sonnet-4-5": {"input": 3.0, "output": 15.0, "cache_read": 0.3, "cache_write": 3.75},
        "claude-haiku-4-5": {"input": 1.0, "output": 5.0, "cache_read": 0.1, "cache_write": 1.25},
    }
    # Kohda's own developers: signed in with one of these emails (comma-separated), a person can have Kohda itself changed
    # from any normal chat. Tasks start from self_branch. Empty = nobody.
    developer_emails: str = ""
    # A GitHub token that can write to self_repo: with it, those tasks need nobody's own GitHub. Empty = the developer's own.
    self_github_token: str = ""
    self_repo: str = "AI-Realestate-Intelligent-Seller/kohda-agent"
    self_branch: str = "standalone-kohda"

    # Logs (core/trace.py). development: DEBUG, every step of a request with files, functions and parameters.
    # production: INFO, requests, Claude and app calls, and errors. KOHDA_LOG_LEVEL (DEBUG, INFO, WARNING…) overrides.
    env: Literal["development", "production"] = "production"
    log_level: str = ""

    @property
    def agent_path(self) -> Path:
        # Cloud mode runs the general assistant (agents/kohda) unless KOHDA_AGENT_DIR says otherwise.
        folder = Path("agents/kohda") if self.mode == "cloud" and "agent_dir" not in self.model_fields_set else self.agent_dir
        return folder if folder.is_absolute() else HOME / folder


def env_file() -> Path:
    """The env file to read: KOHDA_ENV_FILE (relative to kohda/) or .env. Only that one file, never both."""
    name = Path(os.environ.get("KOHDA_ENV_FILE") or ".env")
    return name if name.is_absolute() else HOME / name


@lru_cache
def settings() -> Settings:
    return Settings(_env_file=env_file())
