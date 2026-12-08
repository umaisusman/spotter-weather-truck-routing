import os
import sys
from pathlib import Path

# Vercel's Python builder loads this file from the repository root, where
# neither `config` nor the backend `api` app is importable (the root api/
# function folder would shadow it). Put backend/ first on sys.path.
BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

application = get_wsgi_application()
app = application
