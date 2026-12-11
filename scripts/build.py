"""Главный скрипт: скачивает расписание, замены и звонки, пишет data/*.json.
Запуск:  python scripts/build.py              (боевой режим, нужен интернет)
         python scripts/build.py --fixtures   (по файлам из tests/fixtures, для проверки)"""
import sys, os, json, hashlib, re, tempfile, datetime as dt, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import *
from common import academic_start_year
import college_site, yadisk
from schedule_parser import parse_schedule

# Изменение формата расписания требует повторного разбора даже для прежних PDF.
SCHEDULE_PARSER_VERSION = 3
from changes_parser import parse_changes

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
FIX = "--fixtures" in sys.argv
TODAY = dt.date(2026, 12, 1) if FIX else dt.date.today()

def jload(name, default):
    try: return json.load(open(os.path.join(DATA, name), encoding="utf-8"))
    except Exception: return default

def jsave(name, obj):
    """Пишет файл только если содержимое изменилось (чтобы не плодить коммиты)."""
    txt = json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    path = os.path.join(DATA, name)
    if os.path.exists(path) and open(path, encoding="utf-8").read() == txt: return False
    open(path, "w", encoding="utf-8").write(txt); return True

def sha(path): return hashlib.sha256(open(path, "rb").read()).hexdigest()[:16]

def monday(d): return d - dt.timedelta(days=d.weekday())

def non_study_days(years):
    out = set()
    for year in years:
        # Зима: 1–8 января включительно.
        for day in range(WINTER_START_DAY, WINTER_END_DAY + 1):
            out.add(dt.date(year, 1, day).isoformat())
        # Лето: 1 июля–31 августа включительно.
        cur = dt.date(year, SUMMER_START_MONTH, 1)
        end = dt.date(year, SUMMER_END_MONTH, 31)
        while cur <= end:
            out.add(cur.isoformat())
            cur += dt.timedelta(days=1)
    return sorted(out)

def main():
    os.makedirs(DATA, exist_ok=True)
    meta = jload("meta.json", {})
    errors, changed = [], False
    tmp = tempfile.mkdtemp()

    # ---- 1. страница сайта: ссылки, звонки, семестр
    html, links = None, {}
    if not FIX:
        try:
            html = college_site.fetch_html(); links = college_site.parse_links(html)
        except Exception as e:
            errors.append(f"site: {e}")
    links = {**FALLBACK_LINKS, **links}
    bells, bells_ok = college_site.bells_or_fallback(html)
    if jsave("bells.json", bells): changed = True
    sem = college_site.parse_semester(html) if html else meta.get("semester")

    # ---- 2. расписание по курсам
    hashes = meta.get("schedule_hash", {})
    for course in (1, 2, 3, 4):
        try:
            if FIX:
                if course != 2: continue
                path = os.path.join(ROOT, "tests/fixtures/course2.pdf")
            else:
                items = yadisk.list_files(links[course])
                it = items[0]
                ext = os.path.splitext(it["name"])[1].lower() or ".pdf"
                path = yadisk.download(links[course], it, os.path.join(tmp, f"c{course}{ext}"))
            h = f"v{SCHEDULE_PARSER_VERSION}:{sha(path)}"
            if hashes.get(str(course)) == h and os.path.exists(os.path.join(DATA, f"schedule_c{course}.json")):
                continue
            groups = parse_schedule(path)
            if len(groups) < 3: raise RuntimeError(f"подозрительно мало групп: {len(groups)}")
            if jsave(f"schedule_c{course}.json", {"course": course, "groups": groups}): changed = True
            hashes[str(course)] = h
        except Exception as e:
            errors.append(f"schedule c{course}: {e}"); traceback.print_exc()

    # ---- 3. замены
    old = jload("changes.json", {"days": []})
    days = {d["date"]: d for d in old.get("days", [])}
    # Старые записи ещё не имеют mode. Их исходники при наличии нужно
    # разобрать повторно, даже если хеш файла не изменился.
    needs_mode = {d.get("file") for d in days.values() if "mode" not in d and d.get("file")}
    seen_sha = meta.get("changes_hash", {})
    try:
        if FIX:
            cands = []
            for f in sorted(os.listdir(os.path.join(ROOT, "tests/fixtures"))):
                ext = os.path.splitext(f)[1].lower()
                # В фикстурах могут быть оба типа документа: имя файла не
                # является надёжным признаком режима, его определяет заголовок.
                if f != "course2.pdf" and ext in (".pdf", ".docx", ".doc"):
                    cands.append((os.path.join(ROOT, "tests/fixtures", f), f, "2026-12-01T00:00:00+00:00"))
        else:
            cands = []
            for it in yadisk.list_files(links["changes"]):
                if os.path.splitext(it["name"])[1].lower() not in (".pdf", ".docx", ".doc"): continue
                cands.append((it, it["name"], it.get("modified") or ""))
            cands.sort(key=lambda x: x[2], reverse=True)
            cands = cands[:40]                       # новейшие файлы папки
        for src, name, modified in cands:
            try:
                if FIX: path = src
                else:
                    path = yadisk.download(links["changes"], src, os.path.join(tmp, re.sub(r"[^\w.]", "_", name)))
                h = sha(path)
                # Повторно разбираем не только старые записи без mode, но и
                # ошибочно сохранённые пустые full_schedule. Иначе после
                # исправления парсера тот же PDF навсегда останется с entries=[]:
                # хеш уже был записан, поэтому обычный запуск его пропускал.
                cached_day = days.get(next((k for k, v in days.items() if v.get("file") == name), ""))
                needs_reparse = name in needs_mode or (
                    cached_day is not None and cached_day.get("mode") == "full_schedule"
                    and not cached_day.get("entries")
                )
                if seen_sha.get(name) == h and not needs_reparse: continue
                day = parse_changes(path, TODAY, name)
                day["file"] = name; day["modified"] = modified
                prev = days.get(day["date"])
                if prev is None or (prev.get("modified") or "") <= modified:   # на одну дату побеждает свежий файл
                    days[day["date"]] = day
                seen_sha[name] = h
            except Exception as e:
                errors.append(f"changes {name}: {e}"); traceback.print_exc()
        meta["changes_hash"] = seen_sha
    except Exception as e:
        errors.append(f"changes folder: {e}")
    cutoff = (TODAY - dt.timedelta(days=KEEP_DAYS)).isoformat()
    # Если источник старой записи недоступен, сохраняем её и применяем
    # совместимый default. Новые/перечитанные записи уже содержат mode.
    for d in days.values():
        d.setdefault("mode", "changes")
    days = {k: v for k, v in days.items() if k >= cutoff}
    out = {"days": sorted(days.values(), key=lambda d: d["date"])}
    if jsave("changes.json", out): changed = True

    # ---- 4. опорная неделя (белая/зелёная) из шапок файлов замен
    anchor = meta.get("week_anchor")
    dated = [d for d in out["days"] if d.get("week")]
    if dated:
        last = dated[-1]
        anchor = {"monday": monday(dt.date.fromisoformat(last["date"])).isoformat(), "week": last["week"]}

    # Сохраняем именно обновлённый словарь: иначе хеши вычисляются,
    # но после каждого запуска теряются и все PDF разбираются заново.
    calendar_years = range(TODAY.year - 1, TODAY.year + 3)
    calendar = non_study_days(calendar_years)
    new_meta = {"semester": sem, "week_anchor": anchor, "schedule_hash": hashes,
                "changes_hash": seen_sha, "non_study_days": calendar,
                "bells_from_site": bells_ok,
                "errors": errors, "schema": 1}
    if changed or new_meta != {k: meta.get(k) for k in new_meta}:
        new_meta["data_updated"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes") if changed else meta.get("data_updated")
        jsave("meta.json", new_meta)
    print("changed:", changed, "| errors:", errors)
    return 1 if errors and not changed and len(errors) >= 3 else 0

if __name__ == "__main__":
    sys.exit(main())
