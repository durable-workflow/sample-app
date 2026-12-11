"""Django settings for the shop project.

Every setting that differs between machines comes from the environment.
Orders keep their state in Durable Workflow, so there is no database.
"""

import os
from pathlib import Path

from durable_workflow import EnvironmentConfig

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "django-insecure-development-only")
DEBUG = os.environ.get("DJANGO_DEBUG", "true").lower() == "true"
# Any host in development, so forwarded ports (Codespaces, containers) work.
ALLOWED_HOSTS = os.environ.get("DJANGO_ALLOWED_HOSTS", "*" if DEBUG else "").split(",")

INSTALLED_APPS = [
    "orders",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "shop.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "APP_DIRS": True,
    },
]

WSGI_APPLICATION = "shop.wsgi.application"
ASGI_APPLICATION = "shop.asgi.application"

DATABASES = {}

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = False
USE_TZ = True

# Durable Workflow. The SDK reads the shared DURABLE_WORKFLOW_* variables:
# Client.from_env() in orders/client.py takes the Server URL, token and namespace.
DURABLE_WORKFLOW_TASK_QUEUE = EnvironmentConfig.from_env().task_queue or "orders-python-django"
ORDER_APPROVAL_TIMEOUT_SECONDS = int(os.environ.get("ORDER_APPROVAL_TIMEOUT_SECONDS", "300"))
