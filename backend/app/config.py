import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / '.env')


@dataclass
class Settings:
    app_env: str = field(default_factory=lambda: os.getenv('APP_ENV', 'local'))
    database_url: str = field(default_factory=lambda: os.getenv('DATABASE_URL', f'sqlite:///{ROOT / "data/yandu.db"}'))
    data_dir: Path = field(default_factory=lambda: ROOT / 'data')
    demo_mode: bool = field(default_factory=lambda: os.getenv('DEMO_MODE', 'true').lower() == 'true')
    session_cookie_secure: bool = field(default_factory=lambda: os.getenv('SESSION_COOKIE_SECURE', 'false').lower() == 'true')
    ai_mode: str = field(default_factory=lambda: os.getenv('AI_MODE', 'local'))
    ai_experiments: str = field(default_factory=lambda: os.getenv('AI_EXPERIMENTS', ''))
    recall_shadow_enabled: bool = field(default_factory=lambda: os.getenv('RECALL_VECTOR_SHADOW', 'false').lower() == 'true')
    embedding_mode: str | None = field(default_factory=lambda: os.getenv('EMBEDDING_MODE'))
    model_timeout: float = field(default_factory=lambda: float(os.getenv('MODEL_TIMEOUT_SECONDS', '20')))
    match_attempts: int = field(default_factory=lambda: int(os.getenv('MATCH_MAX_ATTEMPTS', '3')))
    threshold: float = field(default_factory=lambda: float(os.getenv('MATCH_THRESHOLD', '0.82')))
    deepseek_key: str = field(default_factory=lambda: os.getenv('DEEPSEEK_API_KEY', ''))
    deepseek_url: str = field(default_factory=lambda: os.getenv('DEEPSEEK_BASE_URL', 'https://api.deepseek.com'))
    deepseek_model: str = field(default_factory=lambda: os.getenv('DEEPSEEK_MODEL', 'deepseek-chat'))
    intent_model: str | None = field(default_factory=lambda: (os.getenv('INTENT_MODEL') or '').strip() or None)
    item_model: str | None = field(default_factory=lambda: (os.getenv('ITEM_MODEL') or '').strip() or None)
    review_model: str | None = field(default_factory=lambda: (os.getenv('REVIEW_MODEL') or '').strip() or None)
    concept_model: str | None = field(default_factory=lambda: (os.getenv('CONCEPT_MODEL') or '').strip() or None)
    model_thinking: str | None = field(default_factory=lambda: os.getenv('MODEL_THINKING'))
    vision_enabled: bool = field(default_factory=lambda: os.getenv('VISION_ENABLED', 'false').lower() == 'true')
    vision_key: str = field(default_factory=lambda: os.getenv('VISION_API_KEY', ''), repr=False)
    vision_url: str = field(default_factory=lambda: os.getenv('VISION_BASE_URL', 'https://api.qnaigc.com/v1'))
    vision_model: str = field(default_factory=lambda: os.getenv('VISION_MODEL', 'qwen/qwen3.7-flash'))
    vision_thinking: str | None = field(default_factory=lambda: os.getenv('VISION_THINKING', 'disabled') or None)
    vision_timeout: float = field(default_factory=lambda: float(os.getenv('VISION_TIMEOUT_SECONDS', '30')))
    vision_hourly_limit: int = field(default_factory=lambda: int(os.getenv('VISION_HOURLY_LIMIT', '20')))
    embedding_key: str = field(default_factory=lambda: os.getenv('EMBEDDING_API_KEY', ''))
    embedding_url: str = field(default_factory=lambda: os.getenv('EMBEDDING_BASE_URL', 'https://api.openai.com/v1'))
    embedding_model: str = field(default_factory=lambda: os.getenv('EMBEDDING_MODEL', 'text-embedding-3-small'))
    origins: list[str] = field(default_factory=lambda: os.getenv('ALLOWED_ORIGINS', 'http://127.0.0.1:5173,http://localhost:5173,http://127.0.0.1:8000,http://localhost:8000').split(','))
    auth_secret: str = field(default_factory=lambda: os.getenv('AUTH_CODE_SECRET', ''))
    smtp_host: str = field(default_factory=lambda: os.getenv('SMTP_HOST', ''))
    smtp_port: int = field(default_factory=lambda: int(os.getenv('SMTP_PORT', '465')))
    smtp_user: str = field(default_factory=lambda: os.getenv('SMTP_USER', ''))
    smtp_password: str = field(default_factory=lambda: os.getenv('SMTP_PASSWORD', ''))
    smtp_from: str = field(default_factory=lambda: os.getenv('SMTP_FROM', ''))
    chat_retention_days: int = field(default_factory=lambda: int(os.getenv('CHAT_RETENTION_DAYS', '180')))
    chat_email_enabled: bool = field(default_factory=lambda: os.getenv('CHAT_EMAIL_ENABLED', 'false').lower() == 'true')
    public_app_url: str = field(default_factory=lambda: os.getenv('PUBLIC_APP_URL', '').rstrip('/'))
    chat_email_delay_seconds: int = field(default_factory=lambda: int(os.getenv('CHAT_EMAIL_DELAY_SECONDS', '300')))
    chat_email_cooldown_seconds: int = field(default_factory=lambda: int(os.getenv('CHAT_EMAIL_COOLDOWN_SECONDS', '1800')))

    def __post_init__(self):
        if self.vision_enabled and not self.vision_key.strip():
            raise ValueError('Vision publishing requires VISION_API_KEY')
        vision_url = urlparse(self.vision_url)
        if (vision_url.scheme != 'https' or not vision_url.hostname or vision_url.port == 0 or vision_url.username
                or vision_url.password or vision_url.query or vision_url.fragment):
            raise ValueError('VISION_BASE_URL must be an HTTPS API URL')
        if not self.vision_model.strip() or self.vision_thinking not in {None, 'enabled', 'disabled'}:
            raise ValueError('Set VISION_MODEL and a valid VISION_THINKING (enabled, disabled or empty)')
        if not 1 <= self.vision_timeout <= 60 or not 1 <= self.vision_hourly_limit <= 100:
            raise ValueError('Vision timeout must be 1–60 seconds; hourly limit must be 1–100')
        if self.app_env not in {'local', 'production'}:
            raise ValueError('APP_ENV must be local or production')
        if self.ai_mode not in {'local', 'remote'}:
            raise ValueError('AI_MODE must be local or remote')
        if self.embedding_mode is None:
            # A shadow-only key must not switch the buyer-facing retriever to a new model.
            remote_serving = self.ai_mode == 'remote' and self.embedding_key and not self.recall_shadow_enabled
            self.embedding_mode = 'remote' if remote_serving else 'local'
        if self.embedding_mode not in {'local', 'remote'}:
            raise ValueError('EMBEDDING_MODE must be local or remote')
        if self.model_thinking not in {None, 'enabled', 'disabled'}:
            raise ValueError('MODEL_THINKING must be enabled or disabled when set')
        if any(value is not None and not value.strip()
               for value in (self.intent_model, self.item_model, self.review_model, self.concept_model)):
            raise ValueError('Per-node model overrides must not be blank')
        if self.ai_mode == 'remote' and not self.deepseek_key:
            raise ValueError('Remote AI mode requires DEEPSEEK_API_KEY')
        if self.embedding_mode == 'remote' and not self.embedding_key:
            raise ValueError('Remote embedding mode requires EMBEDDING_API_KEY')
        if not 1 <= self.model_timeout <= 120 or not 1 <= self.match_attempts <= 5:
            raise ValueError('Model timeout must be 1–120 seconds; match attempts must be 1–5')
        if not 0 <= self.threshold <= 1:
            raise ValueError('MATCH_THRESHOLD must be between 0 and 1')
        if not 30 <= self.chat_retention_days <= 3650:
            raise ValueError('CHAT_RETENTION_DAYS must be between 30 and 3650')
        if not 60 <= self.chat_email_delay_seconds <= 86400:
            raise ValueError('CHAT_EMAIL_DELAY_SECONDS must be between 60 and 86400')
        if not 300 <= self.chat_email_cooldown_seconds <= 604800:
            raise ValueError('CHAT_EMAIL_COOLDOWN_SECONDS must be between 300 and 604800')
        if self.public_app_url:
            public = urlparse(self.public_app_url)
            port = public.port  # Parsing validates non-numeric and out-of-range ports.
            valid_scheme = public.scheme == 'https' or (
                self.app_env == 'local' and public.scheme == 'http'
                and public.hostname in {'127.0.0.1', 'localhost', '::1'})
            if (not valid_scheme or not public.hostname or port == 0 or public.username or public.password
                    or public.query or public.fragment or public.path not in {'', '/'}):
                raise ValueError('PUBLIC_APP_URL must be an HTTPS site origin (local loopback HTTP is allowed)')
            if self.app_env == 'production' and self.public_app_url not in self.origins:
                raise ValueError('PUBLIC_APP_URL must match the production HTTPS origin')
        if self.chat_email_enabled and not self.chat_email_ready:
            raise ValueError('Chat email requires PUBLIC_APP_URL and SMTP_HOST/SMTP_FROM')
        if self.app_env == 'production':
            if not self.database_url.startswith('postgresql') or self.demo_mode:
                raise ValueError('Production requires PostgreSQL and DEMO_MODE=false')
            if not self.session_cookie_secure or not self.email_auth_ready or not self.smtp_user or not self.smtp_password:
                raise ValueError('Production requires secure cookies and configured email verification')
            if len(self.origins) != 1 or urlparse(self.origins[0]).scheme != 'https' or not urlparse(self.origins[0]).hostname:
                raise ValueError('Production requires one HTTPS origin')

    @property
    def email_auth_ready(self):
        return len(self.auth_secret) >= 32 and bool(self.smtp_host and self.smtp_from)

    @property
    def chat_email_ready(self):
        return self.chat_email_enabled and bool(self.public_app_url and self.smtp_host and self.smtp_from)


NODE_MODEL_FIELDS = {
    'intent_parse': 'intent_model',
    'item_parse': 'item_model',
    'candidate_review': 'review_model',
    'concept_learning': 'concept_model',
}


def model_for(node, settings):
    field_name = NODE_MODEL_FIELDS.get(node)
    return (getattr(settings, field_name) if field_name else None) or settings.deepseek_model
