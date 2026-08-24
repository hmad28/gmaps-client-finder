import os
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent
_db_path = Path(os.getenv("DB_PATH", "data.db")).expanduser()
DB_PATH = str(_db_path if _db_path.is_absolute() else BASE_DIR / _db_path)
HEADLESS = os.getenv("HEADLESS", "true").lower() not in {"0", "false", "no"}
MAX_SCROLL = int(os.getenv("MAX_SCROLL", "10"))
PAGE_TIMEOUT = int(os.getenv("PAGE_TIMEOUT", "30000"))
SCRAPE_TIMEOUT = int(os.getenv("SCRAPE_TIMEOUT", "180"))
DETAIL_TIMEOUT = int(os.getenv("DETAIL_TIMEOUT", "2500"))
ADMIN_TOKEN = os.getenv("ADMIN_TOKEN", "change-me")
ACCESS_PASSCODE = os.getenv("ACCESS_PASSCODE", "").strip()
SESSION_SECRET = os.getenv("SESSION_SECRET", ADMIN_TOKEN).strip()
ACCESS_SESSION_HOURS = max(1, int(os.getenv("ACCESS_SESSION_HOURS", "12")))
ACCESS_COOKIE_SECURE = os.getenv("ACCESS_COOKIE_SECURE", "false").lower() in {"1", "true", "yes"}
HOST = os.getenv("HOST", "127.0.0.1")
PORT = int(os.getenv("PORT", "8080"))
PROXY_SERVER = os.getenv("PROXY_SERVER", "")
PROXY_USERNAME = os.getenv("PROXY_USERNAME", "")
PROXY_PASSWORD = os.getenv("PROXY_PASSWORD", "")
SERPER_API_KEY = os.getenv("SERPER_API_KEY", "")
SERPER_ENDPOINT = os.getenv("SERPER_ENDPOINT", "https://google.serper.dev/search")
SEARCH_PROVIDER = os.getenv("SEARCH_PROVIDER", "ddgs").strip().lower()
if SEARCH_PROVIDER == "searxng":  # migrate config from the previous local-service version
    SEARCH_PROVIDER = "ddgs"
DDGS_REGION = os.getenv("DDGS_REGION", "id-id")
DDGS_BACKEND = os.getenv("DDGS_BACKEND", "auto")
DDGS_PROXY = os.getenv("DDGS_PROXY", "")
CROSSCHECK_TIMEOUT = float(os.getenv("CROSSCHECK_TIMEOUT", "12"))
CROSSCHECK_DELAY = float(os.getenv("CROSSCHECK_DELAY", "0.75"))
CROSSCHECK_CACHE_TTL = int(os.getenv("CROSSCHECK_CACHE_TTL", "86400"))
CROSSCHECK_MAX_CANDIDATES = int(os.getenv("CROSSCHECK_MAX_CANDIDATES", "3"))
