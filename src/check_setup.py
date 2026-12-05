import sys
import importlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import settings

ok_all = True

def report(name, ok, detail=""):
    global ok_all
    ok_all = ok_all and ok
    print(f"[{'OK' if ok else 'FAIL'}] {name} {detail}")

# 1) libraries
for mod in ["requests", "dotenv", "bs4", "lxml", "psycopg",
            "sentence_transformers", "chromadb", "fastapi", "uvicorn"]:
    try:
        importlib.import_module(mod)
        report(f"import {mod}", True)
    except Exception as e:
        report(f"import {mod}", False, str(e))

# 2) folders
for d in ["config", "src", "db", "data", "data/raw"]:
    report(f"folder {d}", (settings.ROOT / d).is_dir())

# 3) .gitignore
gi = settings.ROOT / ".gitignore"
text = gi.read_text() if gi.exists() else ""
for line in [".env", "venv", "chroma_db", "data/raw"]:
    report(f".gitignore has '{line}'", line in text)

# 4) .env
report(".env exists", (settings.ROOT / ".env").exists())
report("SEC_USER_AGENT has an email", "@" in settings.SEC_USER_AGENT)
report("DATABASE_URL password is set",
       bool(settings.DATABASE_URL) and "YOUR_PASSWORD_HERE" not in settings.DATABASE_URL)

# 5) Ollama
try:
    import requests
    r = requests.get(settings.OLLAMA_URL + "/api/tags", timeout=5)
    names = [m["name"] for m in r.json().get("models", [])]
    report("Ollama running", True, f"models: {names}")
    report("llama3.2 pulled", any(n.startswith("llama3.2") for n in names))
except Exception as e:
    report("Ollama running", False, str(e))

# 6) PostgreSQL
try:
    import psycopg
    with psycopg.connect(settings.DATABASE_URL, connect_timeout=5) as conn:
        v = conn.execute("select version()").fetchone()[0]
    report("PostgreSQL connection", True, v[:30])
except Exception as e:
    report("PostgreSQL connection", False, str(e)[:200])

print("\nALL OK" if ok_all else "\nSOME CHECKS FAILED")