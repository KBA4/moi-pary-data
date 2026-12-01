"""Публичные ссылки Яндекс Диска без авторизации (официальный API cloud-api.yandex.net)."""
import requests, time
from config import YA_API

H = {"User-Agent": "Mozilla/5.0 (moi-pary-bot)"}

def _get(url, **params):
    last = None
    for i in range(3):
        try:
            r = requests.get(url, params=params, headers=H, timeout=30)
            if r.status_code == 200: return r.json()
            last = f"HTTP {r.status_code}: {r.text[:200]}"
        except requests.RequestException as e:
            last = str(e)
        time.sleep(2 * (i + 1))
    raise RuntimeError(last)

def meta(public_url, limit=500):
    return _get(YA_API, public_key=public_url, limit=limit, sort="-modified")

def list_files(public_url):
    m = meta(public_url)
    if m.get("type") == "file":
        return [{"name": m["name"], "modified": m.get("modified"), "file": m.get("file"), "path": None}]
    out = []
    for it in m.get("_embedded", {}).get("items", []):
        if it.get("type") == "file":
            out.append({"name": it["name"], "modified": it.get("modified"), "file": it.get("file"), "path": it.get("path")})
    return out

def download(public_url, item, dest):
    href = item.get("file")
    if not href:
        params = {"public_key": public_url}
        if item.get("path"): params["path"] = item["path"]
        href = _get(YA_API + "/download", **params)["href"]
    for i in range(3):
        try:
            r = requests.get(href, headers=H, timeout=90)
            if r.status_code == 200 and r.content:
                open(dest, "wb").write(r.content); return dest
        except requests.RequestException:
            pass
        time.sleep(2 * (i + 1))
    raise RuntimeError("не удалось скачать " + item["name"])
