import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_BACKEND = os.path.join(_ROOT, "backend")
# Root api/ (this Vercel function dir) would shadow Django's backend/api app
# as a namespace package; drop root/cwd from sys.path before Django loads.
sys.path = [
    p for p in sys.path
    if os.path.abspath(p or os.getcwd()) != _ROOT
]
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)
_mod = sys.modules.get("api")
if _mod is not None and not getattr(_mod, "__file__", None):
    del sys.modules["api"]

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
from config.wsgi import application as app  # noqa: E402
