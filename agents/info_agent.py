"""InfoAgent: ob-havo, yangiliklar, ertalabki xulosa va soat/sana."""

from datetime import datetime, timedelta, timezone
import re
import time
import urllib.request
import xml.etree.ElementTree as ET


def tashkent_now() -> datetime:
    return datetime.now(timezone(timedelta(hours=5)))


class InfoAgent:
    name = "info_agent"

    def __init__(self, brief_fn=None):
        self._brief_fn = brief_fn
        self._cache = {"ts": 0.0, "text": ""}

    def can_handle(self, text_low: str) -> bool:
        keys = (
            "ertalabki", "bugun nima gap", "xulosa", "утрен", "сводк",
            "ob-havo", "ob havo", "havo", "об-хаво", "погод",
            "yangilik", "новости", "новост",
            "soat", "vaqt", "соат", "вақт", "нечи", "сколько врем", "время",
            "sana", "nechanchi", "bugun qaysi", "сана", "бугун", "число", "день недели",
        )
        return any(k in text_low for k in keys)

    def handle(self, text: str) -> str:
        low = str(text or "").lower()
        now_uz = tashkent_now()
        if any(k in low for k in ("soat", "vaqt", "соат", "вақт", "нечи", "сколько врем", "время")):
            return f"Hozir soat {now_uz.strftime('%H:%M')}, aka."
        if any(k in low for k in ("sana", "nechanchi", "bugun qaysi", "сана", "бугун", "число", "день недели")):
            days_uz = ["dushanba", "seshanba", "chorshanba", "payshanba", "juma", "shanba", "yakshanba"]
            return f"Bugun {now_uz.strftime('%d.%m.%Y')}, {days_uz[now_uz.weekday()]}, aka."

        include_news = any(k in low for k in ("ertalabki", "bugun nima gap", "xulosa", "yangilik", "утрен", "сводк", "новости", "новост"))
        if callable(self._brief_fn):
            return self._brief_fn(include_news=include_news)
        return self._fallback_brief(include_news=include_news)

    def _fallback_brief(self, include_news: bool = True) -> str:
        now_ts = time.time()
        if include_news and self._cache["text"] and now_ts - self._cache["ts"] < 600:
            return self._cache["text"]
        parts = []
        try:
            url = "https://api.open-meteo.com/v1/forecast?latitude=41.2995&longitude=69.2401&current_weather=true&timezone=Asia%2FTashkent"
            with urllib.request.urlopen(url, timeout=5) as r:
                import json
                cw = json.loads(r.read().decode("utf-8")).get("current_weather", {})
                if "temperature" in cw:
                    parts.append(f"Toshkentda hozir {cw['temperature']}°C.")
        except Exception:
            pass
        if include_news:
            try:
                rss_url = "https://news.google.com/rss?hl=ru&gl=UZ&ceid=UZ:ru"
                with urllib.request.urlopen(rss_url, timeout=5) as r:
                    root = ET.fromstring(r.read())
                titles = []
                for item in root.findall(".//item")[:3]:
                    t = (item.findtext("title") or "").strip()
                    t = re.sub(r"\s*-\s*[^-]+$", "", t)
                    if t:
                        titles.append(t)
                if titles:
                    parts.append("Asosiy yangiliklar: " + "; ".join(titles) + ".")
            except Exception:
                pass
        out = " ".join(parts) or "Hozir ob-havo va yangiliklarni olib bo'lmadi, aka."
        if include_news and parts:
            self._cache["ts"] = now_ts
            self._cache["text"] = out
        return out
