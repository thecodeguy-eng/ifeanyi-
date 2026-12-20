import os
from django.core.wsgi import get_wsgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'crypto_platform.settings')

application = get_wsgi_application()

# Bring the live database up to date when a new deployment starts
# (see crypto_platform/auto_migrate.py).
from crypto_platform.auto_migrate import run_pending_migrations  # noqa: E402
run_pending_migrations()

# Vercel expects 'app' variable
app = application