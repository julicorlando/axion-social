"""Configurações do Axion Social.

Todas as configurações sensíveis ou dependentes de ambiente vêm de
variáveis de ambiente (veja .env.example).
"""

from datetime import timedelta
from pathlib import Path

import environ
from celery.schedules import crontab

BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env(
    DEBUG=(bool, False),
    ALLOWED_HOSTS=(list, []),
    CSRF_TRUSTED_ORIGINS=(list, []),
)
env_file = BASE_DIR / ".env"
if env_file.exists():
    environ.Env.read_env(str(env_file))

DEBUG = env("DEBUG")
SECRET_KEY = env("SECRET_KEY", default="" if not DEBUG else "dev-insecure-key-nao-use-em-producao")
if not SECRET_KEY:
    raise RuntimeError("SECRET_KEY não definida. Configure a variável de ambiente.")

# Domínio público da plataforma, usado nas URLs enviadas à Meta.
SITE_URL = env("SITE_URL", default="http://localhost:8000").rstrip("/")
# Domínios adicionais que também abrem a plataforma (o canônico continua sendo SITE_URL).
EXTRA_DOMAINS = env.list("EXTRA_DOMAINS", default=["axionsocial.dev.br", "www.axionsocial.dev.br"])
ALLOWED_HOSTS = list(dict.fromkeys((env("ALLOWED_HOSTS") or []) + EXTRA_DOMAINS
                                   + ["localhost", "127.0.0.1"]))  # localhost: healthcheck interno
CSRF_TRUSTED_ORIGINS = list(dict.fromkeys((env("CSRF_TRUSTED_ORIGINS") or [SITE_URL])
                                          + [f"https://{d}" for d in EXTRA_DOMAINS]))

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "rest_framework",
    "drf_spectacular",
    "drf_spectacular_sidecar",
    "django_celery_beat",
    # Apps do Axion Social
    "apps.core",
    "apps.accounts",
    "apps.companies",
    "apps.audit",
    "apps.notifications",
    "apps.social_accounts",
    "apps.instagram",
    "apps.media_library",
    "apps.campaigns",
    "apps.publications",
    "apps.scheduler",
    "apps.calendar_editorial",
    "apps.designer",
    "apps.analytics",
    "apps.inbox",
    "apps.artificial_intelligence",
    "apps.subscriptions",
    "apps.system_settings",
    "apps.dashboard",
    "apps.api",
    "apps.mcp_server",
    "apps.growth",
    "apps.reposts",
    "apps.links",
    "apps.ads",
    "apps.team",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "apps.core.middleware.CanonicalOAuthMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "apps.accounts.middleware.SessionTrackingMiddleware",
    "apps.companies.middleware.CurrentCompanyMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.core.context_processors.platform",
            ],
        },
    },
]

DATABASES = {
    "default": env.db("DATABASE_URL", default="postgres://axion:axion@localhost:5432/axion_social"),
}
DATABASES["default"]["CONN_MAX_AGE"] = env.int("DB_CONN_MAX_AGE", default=60)
DATABASES["default"]["CONN_HEALTH_CHECKS"] = True
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

AUTH_USER_MODEL = "accounts.User"
AUTHENTICATION_BACKENDS = ["apps.accounts.backends.EmailBackend"]
LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "dashboard:home"
LOGOUT_REDIRECT_URL = "accounts:login"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 10}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "pt-br"
TIME_ZONE = "America/Recife"
USE_I18N = True
USE_TZ = True  # datas sempre armazenadas em UTC
DEFAULT_COMPANY_TIMEZONE = "America/Recife"
CURRENCY = "BRL"

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]

# Mídias NUNCA são servidas publicamente por MEDIA_URL: o acesso passa por
# views autenticadas ou por URLs assinadas e temporárias (para a Meta).
MEDIA_ROOT = Path(env("MEDIA_ROOT", default=str(BASE_DIR / "media")))
MEDIA_URL = "/_media_interna/"

USE_S3 = env.bool("USE_S3", default=False)
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}
if USE_S3:  # compatível com AWS S3 e MinIO
    STORAGES["default"] = {
        "BACKEND": "storages.backends.s3.S3Storage",
        "OPTIONS": {
            "bucket_name": env("S3_BUCKET"),
            "access_key": env("S3_ACCESS_KEY"),
            "secret_key": env("S3_SECRET_KEY"),
            "endpoint_url": env("S3_ENDPOINT_URL", default=None),
            "region_name": env("S3_REGION", default=None),
            "default_acl": "private",
            "querystring_auth": True,
            "file_overwrite": False,
        },
    }
if env.bool("TESTING", default=False):
    STORAGES["staticfiles"] = {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}

DATA_UPLOAD_MAX_MEMORY_SIZE = 20 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024

# Cache / Redis
REDIS_URL = env("REDIS_URL", default="redis://localhost:6379/0")
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": REDIS_URL,
        "KEY_PREFIX": "axion",
    }
}
if env.bool("TESTING", default=False):
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

SESSION_ENGINE = "django.contrib.sessions.backends.db"
SESSION_COOKIE_AGE = 60 * 60 * 24 * 14
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_HTTPONLY = False

# Segurança em produção
SECURE_HSTS_SECONDS = 0
if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = env.bool("SECURE_SSL_REDIRECT", default=True)
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = env.int("SECURE_HSTS_SECONDS", default=31536000)
    SECURE_HSTS_INCLUDE_SUBDOMAINS = False  # não afetar outros subdomínios do ApPlanner
    SECURE_CONTENT_TYPE_NOSNIFF = True
    SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
X_FRAME_OPTIONS = "DENY"
SECURE_REDIRECT_EXEMPT = [r"^health/$"]

# Chave de criptografia dos tokens e segredos (Fernet). Pode conter várias
# chaves separadas por vírgula para rotação (a primeira é a de escrita).
FIELD_ENCRYPTION_KEYS = env.list("FIELD_ENCRYPTION_KEYS", default=[])

# Bloqueio de login
LOGIN_MAX_ATTEMPTS = env.int("LOGIN_MAX_ATTEMPTS", default=5)
LOGIN_LOCKOUT_MINUTES = env.int("LOGIN_LOCKOUT_MINUTES", default=15)
# Registro de IP (LGPD): "full", "anonymized" ou "off"
IP_LOGGING_MODE = env("IP_LOGGING_MODE", default="anonymized")

# E-mail
EMAIL_HOST = env("EMAIL_HOST", default="")
# Sem SMTP configurado, os e-mails vão para o log (não quebra recuperação de senha nem convites).
EMAIL_BACKEND = env("EMAIL_BACKEND", default="django.core.mail.backends.console.EmailBackend")
if not EMAIL_HOST:
    EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
EMAIL_PORT = env.int("EMAIL_PORT", default=587)
EMAIL_HOST_USER = env("EMAIL_HOST_USER", default="")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", default="")
EMAIL_USE_TLS = env.bool("EMAIL_USE_TLS", default=True)
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="Axion Social <nao-responda@localhost>")

# Meta / Instagram
META_GRAPH_API_VERSION = env("META_GRAPH_API_VERSION", default="v26.0")
INSTAGRAM_APP_ID = env("INSTAGRAM_APP_ID", default="")
INSTAGRAM_APP_SECRET = env("INSTAGRAM_APP_SECRET", default="")
INSTAGRAM_SCOPES = env.list(
    "INSTAGRAM_SCOPES",
    default=[
        "instagram_business_basic",
        "instagram_business_content_publish",
        "instagram_business_manage_comments",
        "instagram_business_manage_insights",
    ],
)
FACEBOOK_APP_ID = env("FACEBOOK_APP_ID", default="")
FACEBOOK_APP_SECRET = env("FACEBOOK_APP_SECRET", default="")
# Identificação da configuração do "Login do Facebook para Empresas" (API do Instagram com login unificado)
FACEBOOK_LOGIN_CONFIG_ID = env("FACEBOOK_LOGIN_CONFIG_ID", default="")
# Configuração com token de usuário (Facebook Login clássico, via Página). Com acesso padrão,
# atende contas que a própria empresa administra, inclusive mensagens do Direct.
FACEBOOK_LOGIN_PAGE_CONFIG_ID = env("FACEBOOK_LOGIN_PAGE_CONFIG_ID", default="")
FACEBOOK_SCOPES = env.list(
    "FACEBOOK_SCOPES",
    default=[
        "instagram_basic",
        "instagram_content_publish",
        "instagram_manage_comments",
        "instagram_manage_insights",
        "pages_show_list",
        "pages_read_engagement",
        "business_management",
    ],
)
# Time de marketing: narração (OpenAI se houver chave; senão voz neural gratuita) e Espião no YouTube (opcional)
TEAM_TTS_VOICE = env("TEAM_TTS_VOICE", default="pt-BR-FranciscaNeural")
TEAM_TTS_MODEL = env("TEAM_TTS_MODEL", default="gpt-4o-mini-tts")
TEAM_TTS_OPENAI_VOICE = env("TEAM_TTS_OPENAI_VOICE", default="nova")
# IA de áudio no próprio servidor (Whisper para legendas, Piper para voz). Modelos baixados na 1ª vez.
TEAM_LOCAL_AI = env.bool("TEAM_LOCAL_AI", default=not env.bool("TESTING", default=False))
TEAM_MODELS_DIR = env("TEAM_MODELS_DIR", default=str(MEDIA_ROOT / "_modelos_ia"))
TEAM_WHISPER_MODEL = env("TEAM_WHISPER_MODEL", default="small")
TEAM_PIPER_VOICE = env("TEAM_PIPER_VOICE", default="pt_BR-faber-medium")
TEAM_LOCAL_THREADS = env.int("TEAM_LOCAL_THREADS", default=2)
YOUTUBE_API_KEY = env("YOUTUBE_API_KEY", default="")
# Tráfego pago (Marketing API): permissões pedidas no "Conectar conta de anúncios".
META_ADS_SCOPES = env.list("META_ADS_SCOPES", default=["ads_read", "ads_management", "business_management"])
# Opcional: configuração do Login do Facebook para Empresas só para anúncios.
META_ADS_LOGIN_CONFIG_ID = env("META_ADS_LOGIN_CONFIG_ID", default="")
META_WEBHOOK_VERIFY_TOKEN = env("META_WEBHOOK_VERIFY_TOKEN", default="")
META_HTTP_TIMEOUT = env.float("META_HTTP_TIMEOUT", default=30.0)
# Validade das URLs assinadas entregues à Meta (containers expiram em 24h)
SIGNED_MEDIA_URL_MAX_AGE = env.int("SIGNED_MEDIA_URL_MAX_AGE", default=60 * 60 * 25)

# Ollama local (opcional). Com OLLAMA_BASE_URL definido, vira o provedor global de IA.
OLLAMA_BASE_URL = env("OLLAMA_BASE_URL", default="")
if OLLAMA_BASE_URL.strip().lower() in ("off", "0", "false", "nao", "não"):
    OLLAMA_BASE_URL = ""
OLLAMA_MODEL = env("OLLAMA_MODEL", default="qwen2.5:3b")
OLLAMA_TIMEOUT = env.float("OLLAMA_TIMEOUT", default=280.0)

# Publicação
PUBLISH_MAX_ATTEMPTS = env.int("PUBLISH_MAX_ATTEMPTS", default=5)
PUBLISH_PROCESSING_TIMEOUT_MINUTES = env.int("PUBLISH_PROCESSING_TIMEOUT_MINUTES", default=20)

# Celery
CELERY_BROKER_URL = env("CELERY_BROKER_URL", default=REDIS_URL)
CELERY_RESULT_BACKEND = None
CELERY_TIMEZONE = "UTC"
CELERY_TASK_ACKS_LATE = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_TIME_LIMIT = 15 * 60
CELERY_TASK_SOFT_TIME_LIMIT = 14 * 60
CELERY_TASK_ALWAYS_EAGER = env.bool("CELERY_TASK_ALWAYS_EAGER", default=False)
# Mídias usadas em publicações já publicadas são apagadas após N dias (0 desliga).
MEDIA_AUTO_DELETE_DAYS = env.int("MEDIA_AUTO_DELETE_DAYS", default=10)

CELERY_BEAT_SCHEDULER = "django_celery_beat.schedulers:DatabaseScheduler"
CELERY_BEAT_SCHEDULE = {
    "link-na-bio-assinaturas": {
        "task": "apps.links.tasks.links_daily_maintenance",
        "schedule": crontab(minute=11, hour=5),
    },
    "apagar-midias-usadas": {
        "task": "apps.media_library.tasks.purge_expired_media_task",
        "schedule": crontab(minute=23, hour=4),
    },
    "recuperar-analises-de-perfil": {
        "task": "apps.growth.tasks.recover_profile_audits",
        "schedule": 60.0,
        "options": {"expires": 55},
    },
    "despachar-publicacoes-vencidas": {
        "task": "apps.scheduler.tasks.dispatch_due_publications",
        "schedule": 60.0,
    },
    "recuperar-publicacoes-travadas": {
        "task": "apps.scheduler.tasks.recover_stuck_publications",
        "schedule": 300.0,
    },
    "reconciliar-publicacoes": {
        "task": "apps.scheduler.tasks.reconcile_pending_publications",
        "schedule": 300.0,
    },
    "renovar-tokens-instagram": {
        "task": "apps.instagram.tasks.refresh_expiring_tokens",
        "schedule": crontab(minute=17, hour=6),
    },
    "expirar-consultas-de-perfil": {
        "task": "apps.core.tasks.purge_old_consultations",
        "schedule": crontab(minute=43, hour=4),
    },
    "expirar-registros-de-exclusao": {
        "task": "apps.companies.tasks.purge_old_deletion_records",
        "schedule": crontab(minute=37, hour=4, day_of_month=1),
    },
    "sincronizar-anuncios": {
        "task": "apps.ads.tasks.sync_all_ads",
        "schedule": crontab(minute=53, hour="*/3"),
    },
    "sincronizar-publico": {
        "task": "apps.analytics.tasks.sync_audience_all",
        "schedule": crontab(minute=29, hour=5, day_of_week=1),
    },
    "sincronizar-metricas": {
        "task": "apps.analytics.tasks.sync_all_accounts",
        "schedule": crontab(minute=41),
    },
    "sincronizacao-rapida-instagram": {
        "task": "apps.analytics.tasks.quick_sync_all",
        "schedule": env.float("QUICK_SYNC_SECONDS", default=180.0),
    },
    "metricas-midias-recentes": {
        "task": "apps.analytics.tasks.recent_insights_all",
        "schedule": crontab(minute="*/30"),
    },
    "garantir-modelo-ollama": {
        "task": "apps.artificial_intelligence.tasks.ensure_ollama_model",
        "schedule": crontab(minute=7, hour="*/6"),
    },
    "alertas-desempenho": {
        "task": "apps.growth.tasks.performance_alerts",
        "schedule": crontab(minute=33, hour=9),
    },
    "atualizar-concorrentes": {
        "task": "apps.growth.tasks.refresh_competitors_task",
        "schedule": crontab(minute=23, hour=7),
    },
    "enviar-relatorios-mensais": {
        "task": "apps.growth.tasks.send_monthly_reports",
        "schedule": crontab(minute=12, hour=8, day_of_month=1),
    },
    "reconciliar-mensagens-recentes": {
        "task": "apps.instagram.tasks.sync_recent_directs",
        "schedule": 180.0,
        "options": {"expires": 170},
    },
    "processar-webhooks-pendentes": {
        "task": "apps.instagram.tasks.process_pending_webhooks",
        "schedule": 120.0,
    },
}

# REST Framework
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "apps.api.authentication.ApiKeyAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": ["apps.api.permissions.HasCompanyContext"],
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 25,
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_THROTTLE_CLASSES": ["rest_framework.throttling.UserRateThrottle"],
    "DEFAULT_THROTTLE_RATES": {"user": "600/hour", "anon": "60/hour"},
}
SPECTACULAR_SETTINGS = {
    "TITLE": "Axion Social API",
    "DESCRIPTION": "API REST do Axion Social. Autentique com o cabeçalho Authorization: Bearer <chave>.",
    "VERSION": "1.0.0",
    "SWAGGER_UI_DIST": "SIDECAR",
    "SWAGGER_UI_FAVICON_HREF": "SIDECAR",
    "REDOC_DIST": "SIDECAR",
    "SERVE_INCLUDE_SCHEMA": False,
}

# Limite de armazenamento padrão por empresa (MB) quando sem plano
DEFAULT_STORAGE_LIMIT_MB = env.int("DEFAULT_STORAGE_LIMIT_MB", default=2048)

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"simple": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "simple"}},
    "root": {"handlers": ["console"], "level": env("LOG_LEVEL", default="INFO")},
    "loggers": {"httpx": {"level": "WARNING"}},
}

PASSWORD_RESET_TIMEOUT = int(timedelta(hours=2).total_seconds())
