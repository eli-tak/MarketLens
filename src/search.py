"""Vector search over the Chroma collection "filings".
CLI:  python src\\search.py "supply chain risks" --ticker NVDA --year 2024 --section item_1a
The embedding model and the Chroma client are created ONCE per process."""
import argparse
import os
import sys
from pathlib import Path

os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
import chromadb

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import settings

EMBED_MODEL = "all-MiniLM-L6-v2"
COLLECTION = "filings"
SECTION_NAMES = ["item_1", "item_1a", "item_7"]

_model = None
_client = None


def get_model():
    global _model
    if _model is None:
        from sentence_transformers import SentenceTransformer
        _model = SentenceTransformer(EMBED_MODEL)
    return _model


def get_collection(create=False):
    global _client
    if _client is None:
        _client = chromadb.PersistentClient(path=str(settings.CHROMA_DIR))
    if create:
        return _client.get_or_create_collection(COLLECTION)
    try:
        return _client.get_collection(COLLECTION)
    except Exception as e:
        raise RuntimeError("Chroma collection 'filings' not found. "
                           "Run src\\build_vectors.py first.") from e


def _build_where(ticker, fiscal_year, section):
    conds = []
    if ticker:
        conds.append({"ticker": ticker.upper()})
    if fiscal_year:
        conds.append({"fiscal_year": int(fiscal_year)})
    if section:
        conds.append({"section": section})
    if not conds:
        return None
    return conds[0] if len(conds) == 1 else {"$and": conds}


def search(query, n_results=5, ticker=None, fiscal_year=None, section=None,
           model=None, collection=None):
    """Return a list of dicts: id, text, ticker, fiscal_year, section, chunk_index, score."""
    model = model or get_model()
    collection = collection or get_collection()
    emb = model.encode([query], normalize_embeddings=True,
                       show_progress_bar=False).tolist()
    res = collection.query(query_embeddings=emb, n_results=n_results,
                           where=_build_where(ticker, fiscal_year, section),
                           include=["documents", "metadatas", "distances"])
    hits = []
    for i, _id in enumerate(res["ids"][0]):
        meta = res["metadatas"][0][i]
        dist = res["distances"][0][i]          # squared L2 on normalized vectors
        hits.append({"id": _id, "text": res["documents"][0][i],
                     "ticker": meta["ticker"], "fiscal_year": meta["fiscal_year"],
                     "section": meta["section"], "chunk_index": meta["chunk_index"],
                     "score": round(1 - dist / 2, 4)})   # = cosine similarity
    return hits


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("query")
    ap.add_argument("--ticker")
    ap.add_argument("--year", type=int)
    ap.add_argument("--section", choices=SECTION_NAMES)
    ap.add_argument("-n", type=int, default=5)
    a = ap.parse_args()
    hits = search(a.query, a.n, a.ticker, a.year, a.section)
    if not hits:
        print("No results.")
    for h in hits:
        print("=" * 78)
        print(f"{h['ticker']} FY{h['fiscal_year']} {h['section']} "
              f"chunk#{h['chunk_index']}  score={h['score']}  id={h['id']}")
        print(h["text"][:500])


if __name__ == "__main__":
    main()