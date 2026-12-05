"""Small SEC client: real User-Agent, max ~8 requests/second, retries."""
import sys
import time
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import settings

MIN_INTERVAL = 0.125  # seconds between requests -> 8 req/s (SEC limit is 10)


class SecError(Exception):
    pass


class SecClient:
    def __init__(self):
        ua = settings.SEC_USER_AGENT
        if "@" not in ua:
            raise SecError("SEC_USER_AGENT in .env must contain your email.")
        self.session = requests.Session()
        self.session.headers.update(
            {"User-Agent": ua, "Accept-Encoding": "gzip, deflate"}
        )
        self._last = 0.0

    def _throttle(self):
        delta = time.monotonic() - self._last
        if delta < MIN_INTERVAL:
            time.sleep(MIN_INTERVAL - delta)
        self._last = time.monotonic()

    def get(self, url, retries=5, timeout=60):
        last = "unknown error"
        for attempt in range(1, retries + 1):
            self._throttle()
            try:
                r = self.session.get(url, timeout=timeout)
            except requests.RequestException as e:
                last = f"network error: {e}"
            else:
                if r.status_code == 200:
                    return r
                last = f"HTTP {r.status_code}"
                if r.status_code not in (403, 429, 500, 502, 503, 504):
                    break  # e.g. 404: retrying will not help
            if attempt < retries:
                wait = min(2 ** attempt, 60)
                if "403" in last or "429" in last:
                    wait = max(wait, 10)
                print(f"   retry {attempt}/{retries - 1} after {wait}s ({last})")
                time.sleep(wait)
        raise SecError(f"{url} -> {last}")


def save_bytes(path: Path, content: bytes):
    """Write to a .part file first, then rename: no half-written files."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".part")
    tmp.write_bytes(content)
    tmp.replace(path)