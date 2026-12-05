"""Phase 5 gate: 5 test questions. Prints answer + database rows + sources for each.
The automatic checks are strict: a numeric answer must contain the exact database value."""
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ask import ask, print_result, fmt, REFUSAL, OllamaError

# (question, kind, [(ticker, fiscal_year, column), ...] values that MUST appear in the answer)
TESTS = [
    ("What was Apple's revenue and net income in fiscal year 2022?", "numbers",
     [("AAPL", 2022, "revenue"), ("AAPL", 2022, "net_income")]),
    ("How did NVIDIA's revenue change from fiscal 2023 to fiscal 2024?", "numbers",
     [("NVDA", 2023, "revenue"), ("NVDA", 2024, "revenue")]),
    ("Compare the total assets of Microsoft and Amazon in 2023.", "numbers",
     [("MSFT", 2023, "total_assets"), ("AMZN", 2023, "total_assets")]),
    ("What supply chain risks did Tesla describe in its 2024 10-K?", "text", []),
    ("What is Tesla CEO's favorite color?", "refusal", []),
]


def value_in_answer(row, col, answer):
    """True if the database value appears in the answer as 394,328 or 394.3 billion."""
    v = row[col]
    if v is None:
        return False
    millions = float(v) / 1e6
    text = answer.replace("$", "")
    candidates = {f"{millions:,.0f}", f"{millions:,.1f}", f"{millions / 1000:,.1f}",
                  f"{millions / 1000:,.2f}", f"{millions / 1000:,.0f}"}
    return any(c in text for c in candidates)


results = []
for q, kind, need in TESTS:
    try:
        res = ask(q)
    except OllamaError as e:
        print("ERROR:", e)
        print("Is Ollama running? Try:  ollama list")
        sys.exit(1)
    print_result(res)
    results.append((q, kind, need, res))

print("\n" + "=" * 78)
print("AUTOMATIC CHECKS (you and I still read the answers above):")
ok_all = True
for i, (q, kind, need, res) in enumerate(results, 1):
    a = res["answer"]
    if kind == "refusal":
        ok = (a == REFUSAL)
        why = "answer is exactly the refusal sentence" if ok else f"answer was: {a!r}"
    elif kind == "numbers":
        by = {(r["ticker"], r["fiscal_year"]): r for r in res["rows"]}
        missing = [(t, y, c) for t, y, c in need
                   if (t, y) not in by or not value_in_answer(by[(t, y)], c, a)]
        ok = (a != REFUSAL and not res["problems"] and not missing)
        why = ("every required database value appears in the answer" if ok
               else f"missing values: {missing}; problems: {res['problems']}")
    else:
        ok = (a != REFUSAL and len(res["passages"]) > 0 and not res["problems"]
              and "[P" in a)
        why = ("answered with citations [P..]" if ok
               else f"refused={a == REFUSAL}, problems={res['problems']}")
    ok_all = ok_all and ok
    print(f"[{'OK' if ok else 'FAIL'}] Q{i} ({kind}): {why}")
print("\nALL OK" if ok_all else "\nSOME CHECKS FAILED")