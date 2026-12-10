import re
DAYS = ['Понедельник', 'Вторник', 'Среда', 'Четверг', 'Пятница', 'Суббота']
# Фамилия И.О.  (допускаем пробелы, дефис в фамилии)
TEACH = re.compile(r"([А-ЯЁ][а-яё]+(?:-[А-ЯЁ][а-яё]+)?)\s*([А-ЯЁ])\.\s?([А-ЯЁ])\.")
# В старых бланках между кодом группы и годом есть пробел
# ("МЧМ 26-1"), а в новых PDF Word иногда склеивает его
# ("МЧМ26-1"). Оба варианта должны давать одно имя группы.
GROUP = re.compile(r"^([А-ЯЁа-яё]{1,6})\s*(\d{2})-(\d)\b")
CAB = re.compile(r"^(М\s?\d{1,3}|\d{1,3})\b")

def normalize_group(group):
    s = re.sub(r"\s+", " ", (group or "").strip())
    m = GROUP.match(s)
    if not m:
        return s
    return f"{m.group(1)} {m.group(2)}-{m.group(3)}{s[m.end():]}"

def teacher_key(m):
    return f"{m.group(1)} {m.group(2)}.{m.group(3)}."

def group_course(group, start_year):
    """'ТМ 25-2' при учебном годе, начавшемся в 2026 -> 2 курс."""
    m = GROUP.match(group)
    if not m:
        return None
    c = start_year - (2000 + int(m.group(2))) + 1
    return c if 1 <= c <= 6 else None

def academic_start_year(today):
    return today.year if today.month >= 8 else today.year - 1
