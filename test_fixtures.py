"""Запуск:  python tests/test_fixtures.py   — проверяет разбор на реальных файлах колледжа."""
import sys, os, datetime as dt
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
from schedule_parser import parse_schedule
from changes_parser import parse_changes
F = os.path.join(os.path.dirname(__file__), "fixtures")

s = parse_schedule(f"{F}/course2.pdf")
assert len(s) == 22, len(s)
# Э 25-1: понедельник, 3 пара: белая неделя — физкультура, зелёная — материаловедение
e = s["Э 25-1"]
mon = lambda w: {c["n"]: c for c in e[w]["0"]}
assert mon("w")[3]["subject"] == "Физическая культура"
assert mon("g")[3]["subject"] == "Материаловедение" and mon("g")[3]["teacher"] == "Тинькова С.Е." and mon("g")[3]["cab"] == "127"
# вторник: есть «Разговоры о важном» (pair 0)
assert any(c["n"] == 0 for c in e["g"]["1"])

ok = bad = 0
for f, d in (("changes_2026-11-30.pdf", 0), ("changes_2026-12-01.pdf", 1), ("changes_2026-12-02.pdf", 2)):
    r = parse_changes(f"{F}/{f}", dt.date(2026, 12, 1))
    assert r["week"] == "g" and r["entries"]
    for en in r["entries"]:
        if en["course"] != 2 or not en.get("old") or "to" not in en or "from" in en: continue
        cell = next((c for c in s.get(en["group"], {}).get("g", {}).get(str(d), []) if c["n"] == en["to"]), None)
        if cell and cell["teacher"] == en["old"]: ok += 1
        else: bad += 1
print(f"замены сошлись с расписанием: {ok}, не сошлись: {bad}")
assert ok >= 50 and bad <= 6
print("OK")
