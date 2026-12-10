"""Конфигурация приложения и константы."""

from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "cache.db"

WIKIDATA_API_URL = "https://www.wikidata.org/w/api.php"
WIKIDATA_SPARQL_URL = "https://query.wikidata.org/sparql"

USER_AGENT = "MusicInfluenceGraph/1.0 (CourseworkProject; Python/requests)"

REQUEST_TIMEOUT_SECONDS = 25
MAX_RETRIES = 2
SPARQL_BATCH_SIZE = 10

CACHE_TTL_SECONDS = 7 * 24 * 60 * 60

DEFAULT_DEPTH = 2
MIN_DEPTH = 1
MAX_DEPTH = 3
DEFAULT_MAX_NODES = 60

COLORS = {
    "bg_canvas": "#0B0F17",
    "bg_card": "#161B22",
    "border": "#30363D",
    "text": "#E5E7EB",
    "muted": "#9CA3AF",
    "root": "#F59E0B",
    "influencer": "#38BDF8",
    "follower": "#10B981",
    "both": "#A78BFA",
    "edge_other": "#64748B",
}
