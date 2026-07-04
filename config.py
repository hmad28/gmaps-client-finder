import os


DB_PATH = os.getenv("DB_PATH", "data.db")
HEADLESS = os.getenv("HEADLESS", "true").lower() not in {"0", "false", "no"}
MAX_SCROLL = int(os.getenv("MAX_SCROLL", "10"))
PAGE_TIMEOUT = int(os.getenv("PAGE_TIMEOUT", "30000"))
ADMIN_TOKEN = os.getenv("ADMIN_TOKEN", "change-me")
HOST = os.getenv("HOST", "127.0.0.1")
PORT = int(os.getenv("PORT", "8080"))
PROXY_SERVER = os.getenv("PROXY_SERVER", "")
PROXY_USERNAME = os.getenv("PROXY_USERNAME", "")
PROXY_PASSWORD = os.getenv("PROXY_PASSWORD", "")
