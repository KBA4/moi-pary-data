"""Разбор файла «Изменение занятий» (PDF / DOCX / DOC) -> dict.
Всё приводится к списку строк таблицы, дальше общая нормализация."""
import re, subprocess, tempfile, os, datetime as dt
from common import TEACH, GROUP, normalize_group, teacher_key, DAYS, group_course, academic_start_year

MONTHS = {m: i + 1 for i, m in enumerate("января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split())}
HEAD = re.compile(r"на\s+(\d{1,2})\s+([а-яё]+)\s*\(([а-яё]+)\)", re.I)

# ---------- чтение сырых данных ----------
def read_pdf(path):
    import pdfplumber
    rows, text = [], ""
    with pdfplumber.open(path) as pdf:
        text = pdf.pages[0].extract_text() or ""
        for p in pdf.pages:
            for t in p.extract_tables():
                rows += t
    return text, rows

def read_docx(path):
    import docx
    d = docx.Document(path)
    text = "\n".join(p.text for p in d.paragraphs)
    rows = []
    for t in d.tables:
        for r in t.rows:
            seen, cells = set(), []
            for c in r.cells:           # python-docx повторяет объединённые ячейки
                if id(c._tc) in seen: cells.append(None)
                else: seen.add(id(c._tc)); cells.append(c.text.strip())
            rows.append(cells)
    if not text.strip() and rows:
        text = ""
    # заголовок иногда лежит в таблице
    for r in rows[:3]:
        text += "\n" + " ".join(x for x in r if x)
    return text, rows

def _ensure_soffice():
    import shutil
    if shutil.which("soffice"): return
    subprocess.run("sudo -n apt-get update -qq && sudo -n apt-get install -y -qq --no-install-recommends libreoffice-writer",
                   shell=True, check=True, timeout=900, stdout=subprocess.DEVNULL)

def read_doc(path):
    """.doc -> .docx через LibreOffice (в GitHub Actions ставится автоматически при первом .doc)."""
    _ensure_soffice()
    out = tempfile.mkdtemp()
    subprocess.run(["soffice", "--headless", "--convert-to", "docx", "--outdir", out, path],
                   check=True, timeout=180, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return read_docx(os.path.join(out, os.path.splitext(os.path.basename(path))[0] + ".docx"))

def read_any(path):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".pdf": return read_pdf(path)
    if ext == ".docx": return read_docx(path)
    if ext == ".doc": return read_doc(path)
    raise ValueError("unsupported " + ext)

# ---------- нормализация ----------
def _t(s): return re.sub(r"\s+", " ", (s or "").replace("\n", " ")).strip()

def parse_pair(s):
    s = _t(s).lower()
    m = re.match(r"^(\d)$", s)
    if m: return {"to": int(m.group(1))}
    m = re.match(r"^с[о]?\s*(\d)\s*на\s*(\d)$", s)
    if m: return {"from": int(m.group(1)), "to": int(m.group(2))}
    return None

def parse_target(s):
    """Ячейка «Провести»: 'Кирюхина Е.И.', 'Улитин В.Н. (БЖ)', 'отпустить', 'учебная практика Порядин В.И.'"""
    s = _t(s)
    if not s: return None
    if "отпуст" in s.lower(): return {"action": "cancel"}
    res = {"action": "replace"}
    ms = list(TEACH.finditer(s))
    rest = s
    if ms:
        res["teachers"] = []
        for m in ms:
            k = teacher_key(m)
            if k not in res["teachers"]: res["teachers"].append(k)
        res["teacher"] = res["teachers"][0]
        for m in reversed(ms): rest = rest[:m.start()] + " " + rest[m.end():]
    mc = re.search(r"(?:каб\.?\s*)?(\b[МM]?\s?\d{2,3})\s*каб\.?|каб\.?\s*([МM]?\s?\d{2,3})", rest, re.I)
    if mc:
        res["cab"] = (mc.group(1) or mc.group(2)).replace(" ", "")
        rest = rest[:mc.start()] + " " + rest[mc.end():]
    note = re.sub(r"[()]", " ", rest)
    note = re.sub(r"\s+", " ", note).strip(" ,;")
    if note: res["note"] = note
    return res

def _norm_text(t):
    t = re.sub(r"-\s*\n\s*", "", t or "")          # перенос слова: «де-\nкабря»
    return re.sub(r"\s+", " ", t).strip()


def detect_mode(text):
    """Определяет тип документа по заголовку на первой странице.

    Заголовки являются контрактом источника: «Расписание занятий» означает
    полный день, «Изменение занятий» — обычный список замен. Для старых
    документов без распознаваемого заголовка оставляем совместимый режим
    ``changes``.
    """
    normalized = _norm_text(text).lower()
    if re.search(r"(?:^|\s)расписание\s+занятий(?:$|\s)", normalized):
        return "full_schedule"
    if re.search(r"(?:^|\s)изменение\s+занятий(?:$|\s)", normalized):
        return "changes"
    return "changes"

MONTH_RE = "|".join(MONTHS)

def find_date(text, name, today):
    """Дата замен: из шапки файла в любом виде («на 4 декабря (пятница)», «на 4 декабря 2026 г.», «на 04.12.2026»),
    а если не нашлась — из названия файла («4 декабря (изм в 15.35).pdf»). Возвращает (date, откуда)."""
    def pick(day, month):
        cand = []
        for y in (today.year - 1, today.year, today.year + 1):
            try: cand.append(dt.date(y, month, day))
            except ValueError: pass
        return min(cand, key=lambda d: abs((d - today).days)) if cand else None
    t = _norm_text(text).lower()
    found = list(re.finditer(r"(?<!\d)(\d{1,2})\s*(" + MONTH_RE + r")", t))
    # предпочитаем «на 4 декабря», а не «утверждаю: 3 декабря»
    found.sort(key=lambda m: 0 if t[max(0, m.start() - 4):m.start()].strip().endswith("на") else 1)
    for m in found:
        d = pick(int(m.group(1)), MONTHS[m.group(2)])
        if d: return d, "шапка"
    m = re.search(r"на\s*(\d{1,2})\.(\d{2})(?:\.(\d{2,4}))?", t)
    if m:
        d = pick(int(m.group(1)), int(m.group(2)))
        if d: return d, "шапка (числами)"
    m = re.search(r"(?<!\d)(\d{1,2})\s*(" + MONTH_RE + r")", (name or "").lower())
    if m:
        d = pick(int(m.group(1)), MONTHS[m.group(2)])
        if d: return d, "название файла"
    return None, None

def parse_changes(path, today=None, name=None):
    today = today or dt.date.today()
    text, rows = read_any(path)
    date, how = find_date(text, name or os.path.basename(path), today)
    if date is None:
        raise ValueError("не найдена дата ни в шапке, ни в названии файла. Начало текста: «%s»" % _norm_text(text)[:160])
    low = _norm_text(text).lower()
    mode = detect_mode(text)
    week = "g" if re.search(r"зел[её]н", low) else ("w" if re.search(r"бел(ая|ой)", low) else None)
    weekday = DAYS[date.weekday()] if date.weekday() < 6 else "Воскресенье"
    start = academic_start_year(date)
    entries, practice = [], {}
    cur_group = None; prev = [None, None, None, None]; in_practice = False; plabel = None
    for r in rows:
        r = list(r)
        c0 = _t(r[0]) if r and r[0] is not None else None
        if c0 and re.match(r"^[1-6]\s*курс", c0, re.I): continue
        if c0 and c0.startswith("Группа"): continue
        if c0 and c0.lower().startswith("практика"):
            in_practice = True; continue
        if in_practice:
            for i, c in enumerate(r):
                v = _t(c)
                if not v: continue
                if v in ("ПП", "УП"): plabel = v; continue
                if v.lower().startswith("выходят"): plabel = "back"; continue
                if GROUP.match(v): practice[normalize_group(v)] = plabel
            continue
        # 4 колонки: группа, пара, заменить, провести; 7 колонок: то же, но «заменить»=r[2], «провести»=r[5]
        if len(r) >= 7: g, p, old, new = r[0], r[1], r[2], r[5]
        elif len(r) >= 4: g, p, old, new = r[0], r[1], r[2], r[3]
        else: continue
        # None = ячейка объединена с предыдущей строкой
        if g is None: g = prev[0]
        if p is None: p = None
        if old is None: old = prev[2]
        if new is None: new = prev[3]
        gt = normalize_group(_t(g))
        if gt and GROUP.match(gt): cur_group = gt
        pp = parse_pair(p)
        if not pp or not cur_group:
            continue
        prev = [g, p, old, new]
        grp_full = cur_group
        sub = None
        ms = re.search(r"\((\d)\s*гр\)", grp_full)
        if ms: sub = int(ms.group(1))
        gname = re.sub(r"\s*\(.*?\)", "", grp_full).strip()
        oldt = _t(old)
        mo = TEACH.search(oldt)
        e = {"group": gname, "course": group_course(gname, start), **pp}
        if sub: e["subgroup"] = sub
        e["old"] = teacher_key(mo) if mo else None
        # В новом бланке «Расписание занятий» колонка «Заменить»
        # содержит номер пары (например, «4»), а не название предмета.
        # Это техническое значение нельзя сохранять как old_text:
        # иначе приложение может показать его вместо предмета.
        # Название восстановится по преподавателю и расписанию группы.
        # У нового бланка встречаются также диапазоны вроде «3 или 4».
        # Это тоже не предмет, а служебная пометка исходной пары.
        old_is_pair_marker = bool(re.fullmatch(r"\d+(?:\s*(?:или|[-–])\s*\d+)?", oldt, re.I))
        if oldt and not mo and not old_is_pair_marker and oldt not in ("---", "-"):
            e["old_text"] = oldt
        tgt = parse_target(new)
        if tgt is None: tgt = {"action": "replace"}
        e.update(tgt)
        entries.append(e)
    if not entries and not practice:
        raise ValueError("в файле не найдено ни одной строки замен (возможно, изменилась таблица). Строк таблицы: %d. Начало текста: «%s»"
                         % (len(rows), _norm_text(text)[:160]))
    return {"date": date.isoformat(), "weekday": weekday, "week": week, "date_from": how,
            "mode": mode, "entries": entries, "practice": practice}

if __name__ == "__main__":
    import sys, json
    r = parse_changes(sys.argv[1], dt.date(2026, 12, 1))
    print(json.dumps({k: v for k, v in r.items() if k != "entries"}, ensure_ascii=False))
    for e in r["entries"]: print(json.dumps(e, ensure_ascii=False))
