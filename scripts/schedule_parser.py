"""Разбор PDF с недельным расписанием одного курса -> dict.
Макет: сверху названия групп (каждая группа = 2 подколонки: белая | зелёная неделя),
слева номер пары; блоки дней разделены красными линиями. Запасной признак — номер пары 1.
Объединённая по горизонтали ячейка (pdfplumber отдаёт None во 2-й подколонке) = пара на обе недели."""
import re, pdfplumber
from collections import Counter
from common import TEACH, CAB, teacher_key

def _lines(s):
    return [re.sub(r"\s+", " ", l).strip() for l in (s or "").split("\n") if l.strip()]

def _build_vocab(tables):
    v = set()
    for t in tables:
        for r in t:
            for c in r:
                for l in _lines(c):
                    for w in re.findall(r"[А-Яа-яЁё\-]{6,}", l):
                        v.add(w.lower())
    return v

def _join_lines(lines, vocab):
    out = ""
    for l in lines:
        if not out:
            out = l; continue
        last = out.split(" ")[-1]; first = l.split(" ")[0]
        if (last + first).lower().strip("-") in vocab and first[:1].islower():
            out += l
        elif out.endswith("-"):
            out += l
        else:
            out += " " + l
    return out

def parse_cell(raw, vocab, surnames):
    s = _join_lines(_lines(raw), vocab)
    if not s or s in ("-", "---"):
        return None
    matches = list(TEACH.finditer(s))
    teacher = cab = None; subject = s
    if matches:
        m = matches[0]
        subject = s[:m.start()].strip()
        teacher = teacher_key(m)
        mc = CAB.match(s[m.end():].strip())
        if mc: cab = mc.group(1).replace(" ", "")
    else:
        words = s.split(" ")
        if len(words) > 2 and words[-1] in surnames:
            teacher = surnames[words[-1]]; subject = " ".join(words[:-1])
    lesson = {"subject": subject, "teacher": teacher, "cab": cab}
    teachers = list(dict.fromkeys(teacher_key(m) for m in matches))
    if len(teachers) > 1:
        lesson["teachers"] = teachers
    return lesson

def _day_starts(page, table):
    # Дневная граница состоит из красных отрезков по всей ширине групп.
    left, _, right, _ = table.bbox
    spans = {}
    for rect in page.rects:
        if rect.get("non_stroking_color") == (1, 0, 0) and rect["height"] < 2 and rect["width"] > 10:
            overlap = min(rect["x1"], right) - max(rect["x0"], left)
            if overlap > 0:
                top = round(rect["top"], 1)
                spans[top] = spans.get(top, 0) + overlap
    boundaries = [top for top, width in spans.items() if width >= (right - left) * 0.8]
    starts = {i for i, row in enumerate(table.rows[2:], 2)
              if any(abs(row.bbox[1] - top) <= 1 for top in boundaries)}
    return starts | {1} if len(starts) == 5 else None


def parse_schedule(path):
    with pdfplumber.open(path) as pdf:
        extracted = [(table.extract(), _day_starts(page, table))
                     for page in pdf.pages for table in page.find_tables()]
    tables = [rows for rows, _ in extracted]
    vocab = _build_vocab(tables)
    cnt = {}
    for t in tables:
        for r in t:
            for c in r:
                for m in TEACH.finditer((c or "").replace("\n", " ")):
                    cnt.setdefault(m.group(1), set()).add(teacher_key(m))
    surnames = {k: next(iter(v)) for k, v in cnt.items() if len(v) == 1}

    groups = {}
    for t, day_starts in extracted:
        if not t or not t[0] or len(t[0]) < 4: continue
        hdr = t[0]
        starts = [c for c in range(2, len(hdr)) if (hdr[c] or "").strip()]
        if not starts: continue
        spans = []
        for i, c in enumerate(starts):
            end = starts[i + 1] if i + 1 < len(starts) else len(hdr)
            spans.append((hdr[c].strip(), c, end))
        day = -1
        for row_index, r in enumerate(t[1:], 1):
            num = (r[1] or "").strip() if len(r) > 1 else ""
            starts_day = row_index in day_starts if day_starts is not None else num == "1"
            if starts_day:
                day += 1
            if day < 0: continue
            pair = int(num) if num.isdigit() else 0   # 0 = «Разговоры о важном»
            for name, c0, c1 in spans:
                left = r[c0]
                if c1 - c0 >= 2:
                    right = r[c0 + 1]
                    if right is None: right = left   # объединённая ячейка
                else:
                    right = left
                for wk, v in (("w", left), ("g", right)):
                    cell = parse_cell(v, vocab, surnames)
                    if not cell: continue
                    cell["n"] = pair
                    groups.setdefault(name, {}).setdefault(wk, {}).setdefault(str(day), []).append(cell)
    for weeks in groups.values():
        days = [lessons for week in weeks.values() for lessons in week.values()]
        teachers_by_subject = {}
        for lessons in days:
            for lesson in lessons:
                if lesson["teacher"]:
                    teachers = lesson.get("teachers", [lesson["teacher"]])
                    teachers_by_subject.setdefault(lesson["subject"], set()).update(teachers)
        for lessons in days:
            for lesson in lessons:
                teachers = teachers_by_subject.get(lesson["subject"], ())
                # Без отметки о подгруппе нельзя выбрать одного из нескольких.
                if lesson["teacher"] is None and len(teachers) == 1:
                    lesson["teacher"] = next(iter(teachers))
            lessons.sort(key=lambda lesson: lesson["n"])
    return groups

if __name__ == "__main__":
    import sys
    g = parse_schedule(sys.argv[1])
    print(len(g), "групп")
    subs = Counter()
    for w in g.values():
        for d in w.values():
            for l in d.values():
                for c in l: subs[c["subject"]] += 1
    for s, n in sorted(subs.items()): print(n, s)
