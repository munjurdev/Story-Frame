"""Django settings for the local StoryFrame web interface."""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "local-development-only-not-for-production")
DEBUG = os.getenv("DJANGO_DEBUG", "true").strip().casefold() in {"1", "true", "yes", "on"}
ALLOWED_HOSTS = ["localhost", "127.0.0.1"]


# Application definition

INSTALLED_APPS = [
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'workspace.apps.WorkspaceConfig',
    'apps.projects',
    'apps.scripts',
    'apps.narration',
    'apps.media_library',
    'apps.scenes',
    'apps.rendering',
    'apps.publishing',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'core.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'core.wsgi.application'


# Database
# https://docs.djangoproject.com/en/5.2/ref/settings/#databases

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        # The database path is overridable for isolated tests/tooling runs;
        # production still uses the default file next to the project.
        'NAME': os.getenv("DJANGO_DB_PATH") or BASE_DIR / "storyframe.sqlite3",
        'TEST': {'NAME': BASE_DIR / 'test_storyframe.sqlite3'},
        # The web app and a background build share this SQLite file. Give writers
        # a busy timeout instead of failing instantly with "database is locked"
        # when the other side is writing for a moment.
        'OPTIONS': {'timeout': 30},
    }
}


# Internationalization
# https://docs.djangoproject.com/en/5.2/topics/i18n/

LANGUAGE_CODE = 'en-us'

TIME_ZONE = 'Asia/Dhaka'

USE_I18N = True

USE_TZ = True


# Static files (CSS, JavaScript, Images)
# https://docs.djangoproject.com/en/5.2/howto/static-files/

STATIC_URL = 'static/'
STATICFILES_DIRS = [BASE_DIR / 'static']

DATA_UPLOAD_MAX_MEMORY_SIZE = 220 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024

# Default primary key field type
# https://docs.djangoproject.com/en/5.2/ref/settings/#default-auto-field

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Maximum wall-clock time for the one-command project build (script, voice,
# stills, render). The web page reports the tail of the build log afterwards.
AUTO_BUILD_TIMEOUT_SECONDS = int(os.getenv("AUTO_BUILD_TIMEOUT_SECONDS", "1800"))

