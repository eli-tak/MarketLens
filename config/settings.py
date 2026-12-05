"""All settings are read from .env. Nothing secret is stored in code."""
import os
from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

SEC_USER_AGENT = os.getenv("SEC_USER_AGENT", "")
DATABASE_URL = os.getenv("DATABASE_URL", "")
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.2")

CHROMA_DIR = ROOT / "chroma_db"
RAW_DIR = ROOT / "data" / "raw"
TICKERS = ["AAPL", "MSFT", "GOOGL", "AMZN", "META", "NVDA", "TSLA"]
FISCAL_YEARS = list(range(2018, 2026))