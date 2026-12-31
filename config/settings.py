"""SlotBook settings. Everything that differs between machines comes from the environment."""

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from django.utils.csp import CSP

BASE_DIR = Path(__file__).resolve().parent.parent

# Local development runs without configuration. Set DJANGO_DEBUG=0 elsewhere.
DEBUG = os.environ.get('DJANGO_DEBUG', '1') == '1'

SECRET_KEY = os.environ.get('DJANGO_SECRET_KEY', '')
if not SECRET_KEY:
    if not DEBUG:
        raise ImproperlyConfigured('Set DJANGO_SECRET_KEY when DJANGO_DEBUG=0.')
    SECRET_KEY = 'insecure-local-development-key'

ALLOWED_HOSTS = [h for h in os.environ.get('DJANGO_ALLOWED_HOSTS', '').split(',') if h]

INSTALLED_APPS = [
    'django.contrib.contenttypes',
    'django.contrib.auth',
    'django.contrib.sessions',
    'django.contrib.staticfiles',
    'django.contrib.postgres',
    'rest_framework',
    'rest_framework.authtoken',
    'drf_spectacular',
    'booking',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.middleware.csp.ContentSecurityPolicyMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

# The screens sign in with the same access key as the API, so there are no passwords.
AUTHENTICATION_BACKENDS = ['booking.web.auth.AccessKeyBackend']
LOGIN_URL = 'signin'
SESSION_COOKIE_AGE = 12 * 60 * 60
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
# Set DJANGO_SECURE_COOKIES=1 behind HTTPS.
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = os.environ.get('DJANGO_SECURE_COOKIES') == '1'
CSRF_FAILURE_VIEW = 'booking.web.views.csrf_failure'

# Only the site's own CSS and images; no inline styles or scripts anywhere.
SECURE_CSP = {
    'default-src': [CSP.SELF],
    'img-src': [CSP.SELF, 'data:'],
    'form-action': [CSP.SELF],
    'frame-ancestors': [CSP.NONE],
    'base-uri': [CSP.NONE],
    'object-src': [CSP.NONE],
}
SECURE_REFERRER_POLICY = 'same-origin'
X_FRAME_OPTIONS = 'DENY'

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.template.context_processors.csrf',
                'django.contrib.auth.context_processors.auth',
                'booking.web.context.who',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'

# PostgreSQL only: slots use a range exclusion constraint that SQLite does not have.
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'HOST': os.environ.get('POSTGRES_HOST', 'localhost'),
        'PORT': os.environ.get('POSTGRES_PORT', '5432'),
        'NAME': os.environ.get('POSTGRES_DB', 'slotbook'),
        'USER': os.environ.get('POSTGRES_USER', 'slotbook'),
        'PASSWORD': os.environ.get('POSTGRES_PASSWORD', ''),
        'CONN_MAX_AGE': 60,
        'CONN_HEALTH_CHECKS': True,
    }
}

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Collected into the image at build time and served by WhiteNoise with long cache headers.
STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
STORAGES = {
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'whitenoise.storage.CompressedManifestStaticFilesStorage'},
}

LANGUAGE_CODE = 'en-us'
USE_I18N = False

# Stored and compared in UTC. Each site has its own time zone for display and opening hours.
TIME_ZONE = 'UTC'
USE_TZ = True

REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': ['rest_framework.authentication.TokenAuthentication'],
    'DEFAULT_PERMISSION_CLASSES': ['rest_framework.permissions.IsAuthenticated'],
    'DEFAULT_RENDERER_CLASSES': ['rest_framework.renderers.JSONRenderer'],
    'DEFAULT_PARSER_CLASSES': ['rest_framework.parsers.JSONParser'],
    'DEFAULT_PAGINATION_CLASS': 'rest_framework.pagination.PageNumberPagination',
    'PAGE_SIZE': 50,
    'EXCEPTION_HANDLER': 'booking.api.errors.handle',
    'UNAUTHENTICATED_USER': None,
    'DEFAULT_SCHEMA_CLASS': 'drf_spectacular.openapi.AutoSchema',
}

# The OpenAPI document at /api/schema, made from the code.
SPECTACULAR_SETTINGS = {
    'TITLE': 'SlotBook API',
    'DESCRIPTION': (
        'Book time slots at the loading docks of a warehouse. Times are stored in UTC and also '
        "given on the site's clock. Send `Authorization: Token <key>` with every request. "
        'Errors are `{"code", "detail", "field"?}` with a stable `code`.'
    ),
    'VERSION': '1.0.0',
    'SERVE_INCLUDE_SCHEMA': False,
    'ENUM_NAME_OVERRIDES': {
        'BookingStatusEnum': 'booking.models.Booking.Status',
        'SlotStatusEnum': [('free', 'free'), ('booked', 'booked'), ('yours', 'yours')],
    },
}


def env_int(name: str, default: int) -> int:
    value = os.environ.get(name, '')
    try:
        return int(value) if value else default
    except ValueError:
        raise ImproperlyConfigured(f'{name} must be a whole number, not {value!r}.') from None


# Operational values that are assumptions until an operator confirms them (docs/RULES.md).
SLOTBOOK = {
    # Carriers book and cancel up to this many minutes before a slot starts.
    'BOOKING_CUTOFF_MINUTES': env_int('SLOTBOOK_BOOKING_CUTOFF_MINUTES', 120),
    # Most pallets one booking can bring: a 13.6 m trailer takes 33 euro pallets.
    'MAX_PALLETS': env_int('SLOTBOOK_MAX_PALLETS', 33),
    # How far ahead the slot list can be asked for.
    'MAX_DAYS_AHEAD': env_int('SLOTBOOK_MAX_DAYS_AHEAD', 60),
    # Allows `manage.py load_demo`. Never on a database with real data: the demo prints
    # access keys for its users.
    'DEMO': env_int('SLOTBOOK_DEMO', 0) == 1,
}

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'handlers': {'console': {'class': 'logging.StreamHandler'}},
    'root': {'handlers': ['console'], 'level': 'INFO'},
}
