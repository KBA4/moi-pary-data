"""Страница расписания: ссылки на файлы и таблица звонков."""
import re, requests
from bs4 import BeautifulSoup
from config import SITE_URL, LINK_TEXT, FALLBACK_LINKS, FALLBACK_BELLS

TIME = re.compile(r"(\d{1,2})[:.](\d{2})\s*[–—-]\s*(\d{1,2})[:.](\d{2})")
DAYNUM = {"понедельник": 0, "вторник": 1, "среда": 2, "четверг": 3, "пятница": 4, "суббота": 5,
          "пн": 0, "вт": 1, "ср": 2, "чт": 3, "пт": 4, "сб": 5}

def fetch_html():
    r = requests.get(SITE_URL, headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
    r.raise_for_status()
    return r.text

def parse_links(html):
    soup = BeautifulSoup(html, "html.parser")
    found = {}
    for a in soup.find_all("a", href=True):
        key = LINK_TEXT.get(re.sub(r"\s+", " ", a.get_text(" ")).strip().lower())
        if key is not None and "disk.yandex" in a["href"]:
            found[key] = a["href"]
    return found

def parse_semester(html):
    m = re.search(r"Расписание учебных занятий[^<\n]{0,80}", html)
    return m.group(0).strip() if m else None

def _hhmm(h, m): return f"{int(h):02d}:{m}"

def parse_bells(html):
    soup = BeautifulSoup(html, "html.parser")
    for tbl in soup.find_all("table"):
        rows = [[re.sub(r"\s+", " ", c.get_text(" ")).strip() for c in tr.find_all(["td", "th"])] for tr in tbl.find_all("tr")]
        if len(rows) < 5 or not any(TIME.search(c) for r in rows for c in r): continue
        hdr = rows[0]
        # колонки: (Занятие, время) парами
        sets, dayset = {}, {}
        for ci in range(1, len(hdr), 2):
            title = hdr[ci].lower()
            days = [DAYNUM[w] for w in re.findall(r"[а-я]+", title) if w in DAYNUM]
            if not days: continue
            name = "std" if len(days) > 1 else ("tue" if days == [1] else ("sat" if days == [5] else f"d{days[0]}"))
            lst = []
            for r in rows[1:]:
                if ci >= len(r): continue
                tm = TIME.search(r[ci]); lab = r[ci - 1].lower()
                if not tm: continue
                mn = re.search(r"(\d+)\s*пара", lab)
                n = int(mn.group(1)) if mn else 0
                lst.append([n, _hhmm(tm.group(1), tm.group(2)), _hhmm(tm.group(3), tm.group(4))])
            if lst:
                sets[name] = lst
                for d in days: dayset[str(d)] = name
        if sets and len(dayset) == 6:
            return {"dayset": dayset, "sets": sets}
    return None

def bells_or_fallback(html):
    try:
        b = parse_bells(html) if html else None
    except Exception:
        b = None
    return b or FALLBACK_BELLS, b is not None
