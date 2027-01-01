import asyncio
import datetime
import json
import time
import os
import pathlib
import sqlite3
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, Dict, List

import httpx
from dotenv import load_dotenv
import re
from google import genai
from google.genai import types
from telethon import TelegramClient, events
from telethon.sessions import StringSession
try:
    import edge_tts
except ImportError:
    edge_tts = None
try:
    from openai import OpenAI
except ImportError:
    OpenAI = None

from generators import build_payment_comparison_report, generate_docx, generate_pdf, generate_xlsx
from knowledge import (
    extract_text_from_file,
    fetch_supabase_summary,
    fetch_taf_students_context,
    fetch_utas_latest_contract,
    find_taf_student_photos,
    fetch_websites_data,
    search_local_directories,
)

load_dotenv()

API_ID = int(os.environ["TG_API_ID"])
API_HASH = os.environ["TG_API_HASH"]
SESSION_NAME = os.getenv("TG_SESSION_NAME", "shaxsiy_akkaunt")
TG_STRING_SESSION = os.getenv("TG_STRING_SESSION", "").strip()
BOT_TOKEN = os.environ["BOT_TOKEN"]
OWNER_ID = int(os.environ["OWNER_TELEGRAM_ID"])

BOSS_USERNAMES = {
    u.strip().lstrip("@").lower()
    for u in os.getenv("BOSS_USERNAMES", "").split(",")
    if u.strip()
}
BOSS_IDS = {
    int(i.strip())
    for i in os.getenv("BOSS_IDS", "").split(",")
    if i.strip().isdigit()
}
FRIEND_IDS = {
    int(i.strip())
    for i in os.getenv("FRIEND_IDS", "").split(",")
    if i.strip().isdigit()
}

GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
NVIDIA_API_KEY = os.getenv("NVIDIA_API_KEY", "").strip()
NVIDIA_MODEL = os.getenv("NVIDIA_MODEL", "nvidia/nemotron-3-ultra-550b-a55b").strip()
NVIDIA_BASE_URL = os.getenv("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1").strip()
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "").strip()
OPENROUTER_MODEL = os.getenv("OPENROUTER_MODEL", "openrouter/free").strip()
OPENROUTER_SITE_URL = os.getenv("OPENROUTER_SITE_URL", "https://bilol-agent.onrender.com").strip()
OPENROUTER_SITE_NAME = os.getenv("OPENROUTER_SITE_NAME", "Bilol AI Agent").strip()
LOCAL_DATA_DIRS = os.getenv("LOCAL_DATA_DIRS", "")
WEBSITE_URLS = os.getenv("WEBSITE_URLS", "")
SUPABASE_URL = os.getenv("SUPABASE_URL", "").rstrip("/")
SUPABASE_ANON_KEY = os.getenv("SUPABASE_ANON_KEY", "")
import hmac
VOICE_SECRET = os.getenv("BILOL_VOICE_SECRET", "bilol_maxfiy_kalit_123")
OWNER_WEB_PIN = os.getenv("OWNER_WEB_PIN", "").strip()
VOICE_PORT = int(os.getenv("PORT", os.getenv("BILOL_VOICE_PORT", "8000")))

WORK_DIR = pathlib.Path("agent_workspace")
DOWNLOADS_DIR = WORK_DIR / "downloads"
OUTPUTS_DIR = WORK_DIR / "outputs"
DB_PATH = WORK_DIR / "agent_memory.db"
DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)
OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)

ai_client = genai.Client(api_key=GEMINI_API_KEY)
nvidia_client = (
    OpenAI(base_url=NVIDIA_BASE_URL, api_key=NVIDIA_API_KEY)
    if (OpenAI is not None and NVIDIA_API_KEY)
    else None
)
user_client = TelegramClient(StringSession(TG_STRING_SESSION), API_ID, API_HASH) if TG_STRING_SESSION else TelegramClient(SESSION_NAME, API_ID, API_HASH)
bot_client = TelegramClient("bot_session", API_ID, API_HASH)

chat_history: List[Dict[str, str]] = []
always_voice: bool = True
known_contacts: Dict[int, str] = {}
last_task_context: Dict[str, Any] = {
    "sender_id": None,
    "sender_name": "",
    "output_file": None,
    "owner_media_file": None,
    "summary": "",
}


def sb_headers() -> Dict[str, str]:
    return {
        "apikey": SUPABASE_ANON_KEY,
        "Authorization": f"Bearer {SUPABASE_ANON_KEY}",
        "Content-Type": "application/json",
    }


def sb_enabled() -> bool:
    return bool(SUPABASE_URL and SUPABASE_ANON_KEY)


def init_db():
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS daily_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                msg_date TEXT NOT NULL,
                msg_time TEXT NOT NULL,
                sender_id INTEGER,
                sender_name TEXT,
                sender_username TEXT,
                is_boss INTEGER DEFAULT 0,
                text TEXT,
                attachment_name TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS boss_tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                sender_name TEXT,
                summary TEXT,
                requested_format TEXT,
                output_file TEXT
            )
            """
        )


def log_incoming_message(
    sender_id: int,
    sender_name: str,
    sender_username: str,
    is_boss: bool,
    text: str,
    attachment_name: str = "",
):
    now = datetime.datetime.now()
    msg_date = now.strftime("%Y-%m-%d")
    msg_time = now.strftime("%H:%M:%S")
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            INSERT INTO daily_messages (msg_date, msg_time, sender_id, sender_name, sender_username, is_boss, text, attachment_name)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (msg_date, msg_time, sender_id, sender_name, sender_username, 1 if is_boss else 0, text, attachment_name),
        )
    if sb_enabled():
        try:
            httpx.post(
                f"{SUPABASE_URL}/rest/v1/agent_daily_messages",
                headers=sb_headers(),
                json={
                    "msg_date": msg_date,
                    "msg_time": msg_time,
                    "sender_id": sender_id,
                    "sender_name": sender_name,
                    "sender_username": sender_username,
                    "is_boss": bool(is_boss),
                    "text": text,
                    "attachment_name": attachment_name,
                },
                timeout=8.0,
            )
        except Exception as exc:
            print(f"Supabase log xatolik: {exc}")


def get_today_messages() -> List[Dict[str, Any]]:
    today = datetime.datetime.now().strftime("%Y-%m-%d")
    if sb_enabled():
        try:
            r = httpx.get(
                f"{SUPABASE_URL}/rest/v1/agent_daily_messages?msg_date=eq.{today}&order=id.asc",
                headers=sb_headers(),
                timeout=8.0,
            )
            if r.status_code == 200:
                return r.json()
        except Exception:
            pass
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT * FROM daily_messages WHERE msg_date = ? ORDER BY id ASC",
            (today,),
        ).fetchall()
    return [dict(r) for r in rows]


def log_boss_task(sender_name: str, summary: str, fmt: str, out_file: str):
    created_at = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            "INSERT INTO boss_tasks (created_at, sender_name, summary, requested_format, output_file) VALUES (?, ?, ?, ?, ?)",
            (created_at, sender_name, summary, fmt, out_file),
        )
    if sb_enabled():
        try:
            httpx.post(
                f"{SUPABASE_URL}/rest/v1/agent_boss_tasks",
                headers=sb_headers(),
                json={
                    "created_at": created_at,
                    "sender_name": sender_name,
                    "summary": summary,
                    "requested_format": fmt,
                    "output_file": out_file,
                },
                timeout=8.0,
            )
        except Exception as exc:
            print(f"Supabase task log xatolik: {exc}")


def get_recent_tasks(limit: int = 10) -> List[Dict[str, Any]]:
    if sb_enabled():
        try:
            r = httpx.get(
                f"{SUPABASE_URL}/rest/v1/agent_boss_tasks?order=id.desc&limit={limit}",
                headers=sb_headers(),
                timeout=8.0,
            )
            if r.status_code == 200:
                return r.json()
        except Exception:
            pass
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT * FROM boss_tasks ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


def is_boss_sender(sender) -> bool:
    if sender is None:
        return False
    if getattr(sender, "id", None) in BOSS_IDS:
        return True
    uname = (getattr(sender, "username", "") or "").lstrip("@").lower()
    return bool(uname and uname in BOSS_USERNAMES)


async def refresh_known_contacts():
    for uid in list(BOSS_IDS | FRIEND_IDS):
        if uid in known_contacts:
            continue
        try:
            ent = await user_client.get_entity(uid)
            name = " ".join(p for p in [getattr(ent, "first_name", ""), getattr(ent, "last_name", "")] if p).strip()
            uname = getattr(ent, "username", "") or ""
            known_contacts[uid] = f"{name or 'Nomalum'} (@{uname})" if uname else (name or str(uid))
        except Exception:
            known_contacts[uid] = str(uid)


def contacts_summary_text() -> str:
    lines = []
    for uid in sorted(BOSS_IDS):
        lines.append(f"- RAHBAR ID={uid}: {known_contacts.get(uid, str(uid))}")
    for uid in sorted(FRIEND_IDS):
        lines.append(f"- DO'ST ID={uid}: {known_contacts.get(uid, str(uid))}")
    return "\n".join(lines) if lines else "Kontaktlar ro'yxati bo'sh" 


def _nvidia_chat_completion(prompt: str, enable_thinking: bool = True) -> str:
    """NVIDIA NIM (nemotron-3-ultra-550b-a55b) streaming so'rov — faqat yakuniy javob matnini qaytaradi."""
    completion = nvidia_client.chat.completions.create(
        model=NVIDIA_MODEL,
        messages=[{"role": "user", "content": prompt}],
        temperature=1,
        top_p=0.95,
        max_tokens=16384,
        extra_body={"chat_template_kwargs": {"enable_thinking": enable_thinking}},
        stream=True,
    )
    out_parts = []
    for chunk in completion:
        if not chunk.choices:
            continue
        delta = chunk.choices[0].delta
        # reasoning_content (ichki o'ylash) foydalanuvchiga chiqmasligi uchun faqat content olinadi
        content = getattr(delta, "content", None)
        if content is not None:
            out_parts.append(content)
    return "".join(out_parts).strip()


def _extract_json_obj(raw_text: str) -> Dict[str, Any]:
    txt = (raw_text or "").strip()
    if txt.startswith("```"):
        txt = re.sub(r"^```(?:json)?\s*", "", txt, flags=re.I)
        txt = re.sub(r"\s*```$", "", txt)
    try:
        return json.loads(txt)
    except Exception:
        m = re.search(r"\{.*\}", txt, re.S)
        if m:
            return json.loads(m.group(0))
        raise


_OPENROUTER_SKIP_REASONING = False

def _openrouter_chat_completion(prompt: str) -> str:
    """OpenRouter API (openrouter/free) orqali so'rov yuboradi (fikrlashsiz, tez)."""
    global _OPENROUTER_SKIP_REASONING
    payload: Dict[str, Any] = {
        "model": OPENROUTER_MODEL,
        "messages": [{"role": "user", "content": prompt}],
    }
    if not _OPENROUTER_SKIP_REASONING:
        payload["reasoning_effort"] = "none"
    headers = {
        "Authorization": f"Bearer {OPENROUTER_API_KEY}",
        "HTTP-Referer": OPENROUTER_SITE_URL,
        "X-Title": OPENROUTER_SITE_NAME,
        "Content-Type": "application/json",
    }
    with httpx.Client(timeout=25.0) as client:
        r = client.post("https://openrouter.ai/api/v1/chat/completions", headers=headers, json=payload)
        if r.status_code == 400 and "reasoning_effort" in payload:
            _OPENROUTER_SKIP_REASONING = True
            payload.pop("reasoning_effort", None)
            r = client.post("https://openrouter.ai/api/v1/chat/completions", headers=headers, json=payload)
        r.raise_for_status()
        data = r.json()
        choices = data.get("choices") or []
        if not choices:
            return ""
        return str((choices[0].get("message") or {}).get("content") or "").strip()


def ai_json(prompt: str) -> Dict[str, Any]:
    if nvidia_client is not None:
        try:
            raw = _nvidia_chat_completion(
                prompt + "\n\nMUHIM: Faqat toza JSON ob'ekt qaytaring, qo'shimcha matn yozmang.",
                enable_thinking=True,
            )
            return _extract_json_obj(raw)
        except Exception as exc:
            print(f"⚠️ NVIDIA Nemotron JSON xato -> keyingi AI sinab ko'riladi: {exc}")
    if OPENROUTER_API_KEY:
        try:
            raw = _openrouter_chat_completion(
                prompt + "\n\nMUHIM: Faqat toza JSON ob'ekt qaytaring, qo'shimcha matn yozmang."
            )
            return _extract_json_obj(raw)
        except Exception as exc:
            print(f"⚠️ OpenRouter JSON xato -> Gemini zaxira ishlatiladi: {exc}")
    resp = ai_client.models.generate_content(
        model=GEMINI_MODEL,
        contents=prompt,
        config={"response_mime_type": "application/json"},
    )
    return json.loads(resp.text)


def tashkent_now():
    from datetime import datetime, timezone, timedelta
    return datetime.now(timezone(timedelta(hours=5)))


_MORNING_BRIEF_CACHE: dict[str, Any] = {"ts": 0.0, "text": ""}

def fetch_morning_brief(include_news: bool = True) -> str:
    """Toshkent ob-havosi (Open-Meteo) + 3 ta asosiy yangilik (RSS), 10 daqiqa keshlanadi."""
    import xml.etree.ElementTree as ET
    now_ts = time.time()
    if include_news and _MORNING_BRIEF_CACHE["text"] and (now_ts - _MORNING_BRIEF_CACHE["ts"]) < 600:
        return str(_MORNING_BRIEF_CACHE["text"])
    now_uz = tashkent_now()
    days_uz = ["dushanba", "seshanba", "chorshanba", "payshanba", "juma", "shanba", "yakshanba"]
    parts = [f"Bugun {now_uz.strftime('%d.%m.%Y')}, {days_uz[now_uz.weekday()]}, soat {now_uz.strftime('%H:%M')}."]
    # 1) Bepul Open-Meteo ob-havo (Toshkent)
    wmap = {
        0: "ochiq havo", 1: "asosan ochiq", 2: "qisman bulutli", 3: "bulutli",
        45: "tuman", 48: "tuman", 51: "yengil yomg'ir", 53: "yomg'ir", 61: "yomg'ir",
        63: "kuchli yomg'ir", 71: "qor", 73: "qor", 80: "jala", 95: "momaqaldiroq",
    }
    try:
        with httpx.Client(timeout=5.0) as client:
            wr = client.get(
                "https://api.open-meteo.com/v1/forecast",
                params={
                    "latitude": 41.2995,
                    "longitude": 69.2401,
                    "current": "temperature_2m,weather_code,wind_speed_10m",
                    "timezone": "Asia/Tashkent",
                },
            )
            if wr.status_code == 200:
                cur = (wr.json() or {}).get("current") or {}
                temp = cur.get("temperature_2m")
                code = int(cur.get("weather_code", -1))
                desc = wmap.get(code, "")
                if temp is not None:
                    parts.append(f"Toshkentda {round(float(temp))} daraja{', ' + desc if desc else ''}.")
    except Exception:
        pass
    # 2) Top 3 yangilik (Google News RSS)
    if include_news:
        try:
            with httpx.Client(timeout=5.0) as client:
                nr = client.get("https://news.google.com/rss?hl=ru&gl=UZ&ceid=UZ:ru")
                if nr.status_code == 200:
                    root = ET.fromstring(nr.text)
                    titles = []
                    for item in root.findall("./channel/item")[:3]:
                        t = (item.findtext("title") or "").split(" - ")[0].strip()
                        if t:
                            titles.append(t)
                    if titles:
                        parts.append("Asosiy yangiliklar: " + ". ".join(titles) + ".")
        except Exception:
            pass
    brief = " ".join(parts)
    if include_news:
        _MORNING_BRIEF_CACHE["ts"] = now_ts
        _MORNING_BRIEF_CACHE["text"] = brief
    return brief


# --- ultron_safety.py dan: API kalit, parol, PIN va tokenlarni yashirish ---
_SECRET_PATTERNS = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(-----END [A-Z ]*PRIVATE KEY-----|$)", re.S),
    re.compile(r"\b(?:sk|rk|pk)-[A-Za-z0-9_-]{16,}"),
    re.compile(r"\bnvapi-[A-Za-z0-9_-]{20,}"),
    re.compile(r"\b(?:ghp|gho|ghu|ghs|github_pat)_[A-Za-z0-9_]{20,}"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
    re.compile(r"\b\d{8,10}:AA[A-Za-z0-9_-]{30,}"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
    re.compile(r"(?i)(password|parol|pin|api[_\s-]?key|token|secret)\s*[:=]\s*['\"]?[^\s'\",;]{4,}"),
]

def redact_secrets(text: str) -> str:
    """Log va tashqi AI so'rovlarida maxfiy kalitlarni [hidden] bilan berkitadi."""
    s = str(text or "")
    for pat in _SECRET_PATTERNS:
        s = pat.sub("[hidden]", s)
    for env_k in ("GEMINI_API_KEY", "NVIDIA_API_KEY", "OPENROUTER_API_KEY", "ELEVENLABS_API_KEY", "BILOL_VOICE_SECRET", "OWNER_WEB_PIN", "UTAS_PASSWORD"):
        val = os.getenv(env_k, "")
        if val and len(val) >= 4 and val in s:
            s = s.replace(val, "[hidden]")
    return s


# --- O'zbek tili aniqlik va sinonim qoidalari (jahl vs asab va tabiiy nutq) ---
UZBEK_LANGUAGE_RULES = (
    "O'ZBEK TILI QOIDALARI: Faqat sof, tabiiy va grammatik to'g'ri o'zbek tilida javob bering. "
    "Ruscha yoki inglizchadan so'zma-so'z tarjima (kalka) va buzuq so'zlar ('so'rovsiz', 'qurilmaizdagi', 'kodli jadvallig'ini') ishlatmang. "
    "Sinonim so'zlarni kontekstga qarab aniq farqlang: "
    "'jahl' — vaqtinchalik qattiq achchiqlanish/g'azablanish (masalan: jahlim chiqdi); "
    "'asab' — ruhiy taranglik, charchoq yoki asabiylashish (masalan: asabim buzildi, asabiylashmang — buni 'jahl' bilan almashtirmang); "
    "'g'azab' — juda kuchli, chuqur norozilik; "
    "'xafa' — ko'ngli og'rish, ranjish; "
    "'vaqt' — soat/muddat, 'payt' — lahza/fursat, 'zamon' — davr. "
    "Qisqa, samimiy va tushunarli gapiring."
)

# --- PilotRules.quickest() dan: parallel tezkor AI poyga-routeri ---
_FAST_ROUTE_ORDER = ["gemini", "nvidia", "openrouter"]
_FAST_ROUTE_LOCK = threading.Lock()

def _call_fast_provider(name: str, full_prompt: str) -> str:
    if name == "gemini":
        resp = ai_client.models.generate_content(model=GEMINI_MODEL, contents=full_prompt)
        return (resp.text or "").strip()
    if name == "nvidia" and nvidia_client is not None:
        return (_nvidia_chat_completion(full_prompt, enable_thinking=False) or "").strip()
    if name == "openrouter" and OPENROUTER_API_KEY:
        return (_openrouter_chat_completion(full_prompt) or "").strip()
    return ""

def ai_text_fast(prompt: str, patience_sec: float = 1.8) -> str:
    """Tezkor ovozli/oddiy javoblar uchun: poyga-router (PilotRules.quickest)."""
    safe_prompt = redact_secrets(prompt)
    if "O'ZBEK TILI QOIDALARI" not in safe_prompt:
        full_prompt = f"{UZBEK_LANGUAGE_RULES}\n\n{safe_prompt}"
    else:
        full_prompt = safe_prompt

    with _FAST_ROUTE_LOCK:
        routes = [
            r for r in _FAST_ROUTE_ORDER
            if (r == "gemini") or (r == "nvidia" and nvidia_client is not None) or (r == "openrouter" and OPENROUTER_API_KEY)
        ]
    if not routes:
        return "Hozir AI kalitlari sozlanmagan, aka."

    import queue
    q: "queue.Queue[tuple[str, str]]" = queue.Queue()
    started = []
    idx = 0

    def _run_one(rname: str):
        try:
            ans = _call_fast_provider(rname, full_prompt)
            q.put((rname, ans))
        except Exception as exc:
            print(f"⚠️ {rname} fast xato: {redact_secrets(str(exc))}")
            q.put((rname, ""))

    while idx < len(routes) or started:
        if idx < len(routes):
            rname = routes[idx]
            idx += 1
            started.append(rname)
            threading.Thread(target=_run_one, args=(rname,), daemon=True).start()
        try:
            timeout = patience_sec if idx < len(routes) else 10.0
            winner, text = q.get(timeout=timeout)
            if winner in started:
                started.remove(winner)
            if text:
                with _FAST_ROUTE_LOCK:
                    if winner in _FAST_ROUTE_ORDER:
                        _FAST_ROUTE_ORDER.remove(winner)
                        _FAST_ROUTE_ORDER.insert(0, winner)
                return text
        except Exception:
            if idx >= len(routes):
                break
    return "Hozir javob olishda qisqa xatolik bo'ldi, aka."



# === BILOL_SUPERVISOR_INIT (Multi-Agent Orchestrator) ===
try:
    from agents import SupervisorAgent as _SupervisorAgent
    BILOL_SUPERVISOR = _SupervisorAgent(
        fast_ai_fn=ai_text_fast,
        brief_fn=fetch_morning_brief,
        tafu_fn=ai_text_fast,
    )
    print(f"🤖 Multi-Agent Supervisor faol: {len(BILOL_SUPERVISOR.roster())} ta agent ulandi.")
except Exception as _sup_exc:
    BILOL_SUPERVISOR = None
    print(f"⚠️ Supervisor yuklanmadi (oddiy rejim): {_sup_exc}")


def ai_text(prompt: str) -> str:
    if nvidia_client is not None:
        try:
            ans = _nvidia_chat_completion(prompt, enable_thinking=True)
            if ans:
                return ans
        except Exception as exc:
            print(f"⚠️ NVIDIA Nemotron xato -> keyingi AI sinab ko'riladi: {exc}")
    if OPENROUTER_API_KEY:
        try:
            ans = _openrouter_chat_completion(prompt)
            if ans:
                return ans
        except Exception as exc:
            print(f"⚠️ OpenRouter xato -> Gemini zaxira ishlatiladi: {exc}")
    resp = ai_client.models.generate_content(model=GEMINI_MODEL, contents=prompt)
    return resp.text.strip()


async def transcribe_voice(file_path: pathlib.Path) -> str:
    ext = file_path.suffix.lower()
    mime_map = {
        ".ogg": "audio/ogg",
        ".oga": "audio/ogg",
        ".mp3": "audio/mp3",
        ".wav": "audio/wav",
        ".m4a": "audio/mp4",
        ".aac": "audio/aac",
    }
    mime = mime_map.get(ext, "audio/ogg")
    audio_bytes = file_path.read_bytes()
    resp = ai_client.models.generate_content(
        model=GEMINI_MODEL,
        contents=[
            "Ushbu ovozli xabarda foydalanuvchi nima degan? Faqat aytilgan gapning aniq matnini o'zbek tilida yozing, ortiqcha izoh qo'shmang.",
            types.Part.from_bytes(data=audio_bytes, mime_type=mime),
        ],
    )
    return (resp.text or "").strip()


async def text_to_voice_file(text: str, out_path: pathlib.Path) -> pathlib.Path | None:
    clean = re.sub(r"[*_`#>]+", "", text or "").strip()
    if not clean:
        return None
    out_path.parent.mkdir(parents=True, exist_ok=True)
    # 1) Agar ElevenLabs kalit va ovoz kodi bo'lsa, birinchi shundan (Bilolning o'z ovozi)
    global _EL_DISABLED_UNTIL
    if ELEVENLABS_API_KEY and ELEVENLABS_VOICE_ID and time.time() >= _EL_DISABLED_UNTIL:
        try:
            mp3_bytes = await asyncio.to_thread(
                elevenlabs_tts_bytes, clean[:1200], ELEVENLABS_VOICE_ID, ELEVENLABS_API_KEY
            )
            if mp3_bytes and len(mp3_bytes) > 500:
                out_path.write_bytes(mp3_bytes)
                return out_path
        except Exception as el_exc:
            if "401" in str(el_exc) or "402" in str(el_exc):
                _EL_DISABLED_UNTIL = time.time() + 21600
            print(f"⚠️ ElevenLabs TTS fallback -> EdgeTTS: {el_exc}")
    # 2) Zaxira: Edge TTS (uz-UZ-SardorNeural)
    if edge_tts is None:
        return None
    try:
        comm = edge_tts.Communicate(clean[:1500], "uz-UZ-SardorNeural")
        await comm.save(str(out_path))
        return out_path if out_path.exists() else None
    except Exception as exc:
        print(f"⚠️ Ovoz yaratishda xatolik: {exc}")
        return None


async def collect_all_context(query: str) -> str:
    local_ctx = search_local_directories(LOCAL_DATA_DIRS, query)
    taf_ctx, web_ctx, sb_ctx = await asyncio.gather(
        fetch_taf_students_context(query),
        fetch_websites_data(WEBSITE_URLS),
        fetch_supabase_summary(SUPABASE_URL, SUPABASE_ANON_KEY),
    )
    parts = [p for p in [taf_ctx, local_ctx, web_ctx, sb_ctx] if p.strip()]
    return "\n\n".join(parts) if parts else "Lokal papkalar va veb-saytlardan mos ma'lumot topilmadi."


async def handle_boss_task(
    sender_id: int,
    sender_name: str,
    msg_text: str,
    attachment_text: str,
    att_name: str = "",
    is_boss: bool = True,
):
    has_file = bool(att_name or attachment_text.strip())
    combined = f"Xabar matni:\n{msg_text}\n\nBiriktirilgan fayl ({att_name}) matni:\n{attachment_text}".strip()
    detect_prompt = f"""
Siz shaxsiy yordamchi AI agentsiz. {"Rahbar" if is_boss else "Do'st/Hamkor"} ({sender_name}) dan kelgan quyidagi xabar va faylni tahlil qiling.
Javobni faqat JSON formatida qaytaring:
{{
  "is_task": true yoki false,
  "task_summary": "Muammo yoki topshiriqning qisqa mazmuni (o'zbek tilida)",
  "requested_format": "docx" | "xlsx" | "pdf" | "text",
  "search_keywords": "kompyuter va saytdan qidirish uchun kalit so'zlar"
}}
Qoida: Agar fayl biriktirilgan bo'lsa va faqat ko'rish/solishtirish so'ralgan bo'lsa, "requested_format": "text" qiling (faylni o'zgartirmang). Agar to'ldirish/yangi hujjat so'ralgan bo'lsa, mos "xlsx" yoki "docx" tanlang.

Xabar:
{combined[:8000]}
"""
    try:
        analysis = ai_json(detect_prompt)
    except Exception as exc:
        await bot_client.send_message(OWNER_ID, f"⚠️ {sender_name} xabarini tahlil qilishda xatolik: {exc}")
        return

    if not analysis.get("is_task") and not has_file:
        label = "Rahbardan xabar" if is_boss else "Do'stingizdan xabar"
        await bot_client.send_message(
            OWNER_ID,
            f"📩 **{label}** ({sender_name}, ID: `{sender_id}`):\n{msg_text[:800]}",
        )
        return

    fmt = analysis.get("requested_format", "docx" if has_file else "text").lower()
    if fmt not in {"pdf", "docx", "xlsx", "text"}:
        fmt = "docx" if has_file else "text"
    if has_file and fmt == "text":
        fmt = "xlsx" if att_name.lower().endswith((".xlsx", ".csv")) else "docx"

    context_data = await collect_all_context(analysis.get("search_keywords", msg_text or att_name))

    build_prompt = f"""
{sender_name} quyidagi xabar/faylni yubordi:
{combined[:6000]}

Topshiriq / Muammo mazmuni: {analysis.get('task_summary')}
Kerakli javob fayl formati: {fmt}

Foydalanuvchining kompyuteridagi fayllar, veb-saytlar va Supabase bazasidan olingan qo'shimcha ma'lumotlar:
{context_data[:20000]}

MUHIM QOIDA:
1. Rahbar yoki do'st yuborgan Word/Excel/PDF fayl — bu **NAMUNA (shablon)**! Uning tuzilishi, sarlavhalari va jadval ustunlarini aynan saqlab qoling.
2. Namunadagi bo'sh kataklar, jadvallar va ma'lumotlarni to'ldirish uchun yuqoridagi veb-saytdan (`https://killer000004.github.io/TAF-TYUTOR-IQTISODIYOT/` va boshqa sayt/Supabase bazasidan) olingan REAL ma'lumotlardan foydalaning.
3. Tayyor to'ldirilgan hujjatni O'zbek tilida {fmt.upper()} formatida tuzing.
Javobni faqat quyidagi JSON shaklida bering:
{{
  "title": "Hujjat sarlavhasi (Yechim)",
  "summary": "Muammo ko'rib chiqildi va hal qilindi: qisqa aniq xulosa",
  "sections": [
    {{"heading": "Muammo tahlili", "content": "Batafsil tahlil"}},
    {{"heading": "Yechim va tavsiyalar", "content": "Aniq hal qilingan yechim"}}
  ],
  "table": [
    ["Band / Ko'rsatkich", "Holat / Yechim", "Izoh"],
    ["1-band", "Hal qilindi", "Batafsil ma'lumot"]
  ]
}}
"""
    try:
        doc_data = ai_json(build_prompt)
    except Exception as exc:
        await bot_client.send_message(OWNER_ID, f"⚠️ Yechim faylini tuzishda xatolik: {exc}")
        return

    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    out_file = None
    if fmt == "pdf":
        out_file = generate_pdf(doc_data, OUTPUTS_DIR / f"yechim_{ts}.pdf")
    elif fmt == "docx":
        out_file = generate_docx(doc_data, OUTPUTS_DIR / f"yechim_{ts}.docx")
    elif fmt == "xlsx":
        out_file = generate_xlsx(doc_data, OUTPUTS_DIR / f"yechim_{ts}.xlsx")

    log_boss_task(
        sender_name,
        analysis.get("task_summary", ""),
        fmt,
        str(out_file) if out_file else "",
    )

    last_task_context["sender_id"] = sender_id
    last_task_context["sender_name"] = sender_name
    last_task_context["output_file"] = str(out_file) if out_file else None
    last_task_context["summary"] = doc_data.get("summary", "")

    role_txt = "Rahbar" if is_boss else "Ro'yxatdagi foydalanuvchi"
    caption = (
        f"✅ **Muammo ko'rib chiqildi va yechimini tayyorladim!**\n"
        f"👤 **Kimdan ({role_txt}):** {sender_name} (ID: `{sender_id}`)\n"
        f"📌 **Mazmuni:** {analysis.get('task_summary')}\n"
        f"📄 **Tayyor fayl:** {fmt.upper()}\n\n"
        f"💬 **Yechim:** {doc_data.get('summary', '')[:550]}\n\n"
        f"👉 Shu faylni **{sender_name}** ga yuborishimni istasangiz, **`yubor`** deb yozing (yoki ovozda ayting)."
    )
    if out_file and out_file.exists():
        await bot_client.send_file(OWNER_ID, str(out_file), caption=caption)
    else:
        await bot_client.send_message(OWNER_ID, caption)


@user_client.on(events.NewMessage(incoming=True))
async def on_personal_message(event):
    if not event.is_private:
        return
    sender = await event.get_sender()
    if getattr(sender, "bot", False) or getattr(sender, "is_self", False):
        return

    sender_id = getattr(sender, "id", 0)
    full_name = " ".join(
        p for p in [getattr(sender, "first_name", ""), getattr(sender, "last_name", "")] if p
    ).strip() or "Noma'lum"
    username = getattr(sender, "username", "") or ""
    if sender_id:
        known_contacts[sender_id] = f"{full_name} (@{username})" if username else full_name
    msg_text = event.raw_text or ""
    boss = is_boss_sender(sender)
    is_friend = sender_id in FRIEND_IDS

    att_name = ""
    att_text = ""
    if event.media and event.file:
        att_name = event.file.name or f"fayl_{event.id}"
        saved_path = await event.download_media(file=str(DOWNLOADS_DIR / att_name))
        if saved_path:
            att_text = extract_text_from_file(pathlib.Path(saved_path))

    log_incoming_message(sender_id, full_name, username, boss, msg_text, att_name)

    if boss or is_friend:
        await handle_boss_task(
            sender_id=sender_id,
            sender_name=full_name,
            msg_text=msg_text,
            attachment_text=att_text,
            att_name=att_name,
            is_boss=boss,
        )


@bot_client.on(events.NewMessage)
async def on_owner_chat(event):
    global always_voice
    print(f"📩 Botga xabar keldi: sender_id={event.sender_id}, OWNER_ID={OWNER_ID}, text={event.raw_text!r}")
    if event.sender_id != OWNER_ID:
        return

    is_voice = bool(getattr(event.message, "voice", None) or getattr(event.message, "audio", None))
    user_msg = (event.raw_text or "").strip()

    if event.media and not is_voice:
        try:
            fname = (event.file.name if event.file and event.file.name else None) or f"owner_media_{event.id}.jpg"
            saved_owner_media = await event.download_media(file=str(DOWNLOADS_DIR / fname))
            if saved_owner_media:
                saved_p = pathlib.Path(saved_owner_media)
                last_task_context["owner_media_file"] = str(saved_p)
                extracted = ""
                if saved_p.suffix.lower() in {".xlsx", ".xls", ".csv", ".docx", ".pdf", ".txt", ".md"}:
                    try:
                        extracted = extract_text_from_file(saved_p, max_chars=20000) or ""
                    except Exception as ex_e:
                        print(f"Fayl matnini o'qishda xato: {ex_e}")
                last_task_context["owner_media_text"] = extracted
                if not user_msg:
                    info = f" ({len(extracted)} belgi o'qildi)" if extracted else ""
                    await event.reply(
                        f"📎 Fayl qabul qilindi (`{saved_p.name}`){info}. Endi nima qilay?\n"
                        f"• *Ichini bazang bilan solishtir* (faylni o'zgartirmasdan tahlil qiladi)\n"
                        f"• *Rahbarga yubor* (o'zgartirmasdan asl faylni yuboradi)"
                    )
                    return
        except Exception as exc:
            await event.reply(f"⚠️ Faylni saqlashda xatolik: {exc}")
            return

    if is_voice and not user_msg:
        try:
            v_ext = ".ogg" if getattr(event.message, "voice", None) else ".mp3"
            v_path = DOWNLOADS_DIR / f"voice_{event.id}{v_ext}"
            saved = await event.download_media(file=str(v_path))
            if saved:
                user_msg = await transcribe_voice(pathlib.Path(saved))
                print(f"🎤 Ovoz matnga o'girildi: {user_msg!r}")
        except Exception as exc:
            await event.reply(f"⚠️ Ovozni tushunishda xatolik: {exc}")
            return

    if not user_msg:
        return

    if user_msg.lower() == "/start":
        await event.reply(
            "Assalomu alaykum, do'stim! Men Bilol — shaxsiy AI agentingizman.\n\n"
            "• Rahbar va do'stlardan kelgan Word/Excel/PDF fayllarni o'qib, yechimini Word/Excel qilib beraman.\n"
            "• Biror ID yoki odamga xabar/fayl yuborish uchun shunchaki ayting (masalan: *Rahbarga yubor* yoki *7432307145 ga salom deb yoz*).\n"
            "• `/bugun` — bugun kimlar yozgani.\n"
            "• `/topshiriqlar` — oxirgi topshiriqlar.\n"
            "• `/kimlar` — ro'yxatdagi barcha ID lar va ismlar.\n"
            "• `/ovoz` — har doim ovoz bilan javob berish rejimini yoqish/o'chirish."
        )
        return

    if user_msg.lower() == "/ovoz":
        always_voice = not always_voice
        holat = "YOQILDI (endi har doim ovoz bilan ham javob beraman)" if always_voice else "O'CHIRILDI (faqat ovozli xabarlarga ovoz bilan javob beraman)"
        await event.reply(f"🎙️ Ovozli javob rejimi: **{holat}**")
        return

    if user_msg.lower() == "/kimlar":
        await refresh_known_contacts()
        await event.reply(f"👥 **Ro'yxatdagi ID lar:**\n{contacts_summary_text()}")
        return

    if user_msg == "/bugun" or any(
        k in user_msg.lower() for k in ["bugun kimlar", "kimlar yozdi", "kimlar chiqqan", "bugungi xabar"]
    ):
        rows = get_today_messages()
        if not rows:
            await event.reply("Bugun shaxsiy Telegram akkauntingizga hali hech kim yozmagan.")
            return
        formatted = "\n".join(
            f"- [{r['msg_time']}] {r['sender_name']} (@{r['sender_username'] or 'yoq'}){' [RAHBAR]' if r['is_boss'] else ''}: {r['text']} {('[Fayl: ' + r['attachment_name'] + ']') if r['attachment_name'] else ''}"
            for r in rows
        )
        summary = ai_text(
            f"Quyida bugun foydalanuvchining shaxsiy Telegramiga kelgan barcha xabarlar ro'yxati bor.\n"
            f"Har bir odam bo'yicha kim yozgani va nima haqida yozganini o'zbek tilida chiroyli, qisqa va aniq xulosa qilib bering:\n\n{formatted[:15000]}"
        )
        await event.reply(summary)
        return

    if user_msg == "/topshiriqlar":
        tasks = get_recent_tasks()
        if not tasks:
            await event.reply("Hozircha rahbarlardan aniqlangan topshiriqlar yo'q.")
            return
        txt = "\n\n".join(
            f"• [{t['created_at']}] **{t['sender_name']}** ({t['requested_format'].upper()}): {t['summary']}"
            for t in tasks
        )
        await event.reply(txt)
        return

    await refresh_known_contacts()
    today_rows = get_today_messages()
    today_brief = "\n".join(
        f"[{r['msg_time']}] {r['sender_name']} (ID:{r.get('sender_id')}): {r['text'][:200]}"
        for r in today_rows[-20:]
    )
    chat_history.append({"role": "user", "content": user_msg})
    recent_history = "\n".join(f"{m['role']}: {m['content']}" for m in chat_history[-8:])

    owner_file_path = last_task_context.get("owner_media_file") or ""
    owner_file_text = last_task_context.get("owner_media_text") or ""
    owner_file_name = pathlib.Path(owner_file_path).name if owner_file_path else ""


    # Agar foydalanuvchi Excel/CSV to'lov faylini tashlab, baza bilan solishtirish (% / qarzdorlar + rasm) ni so'rasa
    ulow_pay = user_msg.lower()
    if (
        owner_file_path
        and pathlib.Path(owner_file_path).suffix.lower() in {".xlsx", ".csv"}
        and any(w in ulow_pay for w in ["%", "foiz", "qarz", "qarzdor", "to'lamagan", "tolamagan", "to'lov", "tolov", "shartnoma", "kontrakt", "solishtir", "taqqosla", "hamma", "hammasi", "barcha", "guruh", "yo'nalish", "yonalish"])
        and any(w in ulow_pay for w in ["baza", "solishtir", "taqqosla", "exzel", "excel", "word", "docx", "tayyorla", "chiqar", "ro'yxat", "royxat", "rasm", "qarzdor"])
    ):
        m_thr = re.search(r"(\d{1,3})\s*(?:%|foiz)", ulow_pay)
        wants_all = any(w in ulow_pay for w in ["hamma", "hammasi", "hammasini", "barcha", "barchasi", "barchasini", "to'liq", "toliq", "umumiy"])
        wants_debtors = any(w in ulow_pay for w in ["qarz", "qarzdor", "to'lamagan", "tolamagan"])
        if m_thr and not wants_all:
            cmp_mode = "pct"
            thr = float(m_thr.group(1))
            label_uz = f"≤{int(thr)}%"
            fname_tag = f"qarzdorlar_{int(thr)}pct"
        elif wants_all or not wants_debtors:
            cmp_mode = "all"
            thr = 40.0
            label_uz = "barcha talabalar"
            fname_tag = "barcha_talabalar"
        else:
            cmp_mode = "debtors"
            thr = 0.0
            label_uz = "qarzdorlar / to'lamaganlar"
            fname_tag = "qarzdorlar"
        out_fmt = "docx" if any(w in ulow_pay for w in ["word", "docx"]) else "xlsx"
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        out_file = OUTPUTS_DIR / f"{fname_tag}_{ts}.{out_fmt}"
        await event.reply(
            f"⏳ `{owner_file_name}` dagi BARCHA talabalar TAF-TYUTOR bazasi (428+) bilan solishtirilyapti "
            f"(rejim: **{label_uz}**, rasm + guruh + yo'nalish bilan {out_fmt.upper()})..."
        )
        try:
            rep = await build_payment_comparison_report(
                pathlib.Path(owner_file_path),
                out_file,
                threshold_pct=thr,
                fmt=out_fmt,
                include_photos=True,
                mode=cmp_mode,
            )
            if rep.get("error"):
                await event.reply(f"❌ {rep['error']}")
                return
            last_task_context["output_file"] = str(out_file)
            top_grp = ", ".join(f"{g}: {c}" for g, c in (rep.get("group_counts") or [])[:8])
            summary = (
                f"✅ **To'liq solishtirish yakunlandi ({label_uz})!**\n"
                f"• Fayldagi jami qatorlar: **{rep['total_file_rows']}**\n"
                f"• TAF-TYUTOR bazasidagi jami talabalar: **{rep['total_taf']}**\n"
                f"• Baza bilan mos kelgan: **{rep['matched']}**\n"
                f"• **Hisobotga kiritildi ({label_uz}): {rep['flagged_count']} nafar** (rasm joylandi: {rep['photos_embedded']} ta)\n"
                f"• To'lov faylida topilmagan baza talabalari: **{rep['missing_count']} nafar**\n"
                + (f"• Guruhlar (top): {top_grp}" if top_grp else "")
            )
            await bot_client.send_file(event.chat_id, str(out_file), caption=summary[:950], reply_to=event.id)
            if always_voice:
                v_out = OUTPUTS_DIR / f"pay_cmp_{event.id}.mp3"
                v_file = await text_to_voice_file(
                    f"Solishtirish yakunlandi. {rep['total_taf']} ta talaba tekshirildi. "
                    f"{int(thr)} foiz va undan past to'lagan hamda qarzdorlar soni {rep['flagged_count']} nafar. "
                    f"Faylda topilmaganlar {rep['missing_count']} nafar. Tayyor faylni yubordim.",
                    v_out,
                )
                if v_file:
                    await bot_client.send_file(event.chat_id, str(v_file), voice_note=True, reply_to=event.id)
            return
        except Exception as pe:
            print("build_payment_comparison_report xato:", pe)
            await event.reply(f"⚠️ Solishtirishda xatolik: {pe}")
            return

    extra_ctx = ""
    need_ctx_kw = ["fayl", "sayt", "hujjat", "tayyorla", "pdf", "word", "excel", "exzel", "jadval", "davomat", "guruh", "talaba", "para", "dars", "etaj", "yechim", "muammo", "http", "tyutor", "taf", "iqtisodiyot", "baza", "malumot", "ma'lumot", "qancha", "nechta", "soni", "statistika", "royxat", "ro'yxat", "oquvchi", "o'quvchi", "veb", "rasm", "rasmi", "rasmini", "rasmlar", "rasim", "rasimi", "rasimini", "rasimni", "foto", "surat", "3x4", "obyektivka", "shartnoma", "shartnomasi", "shartnomasini", "kontrakt", "jshshr", "jshr", "pinfl", "solishtir", "taqqosla", "tekshir", "farqi", "tahlil", "namuna"]
    if owner_file_text or any(w in user_msg.lower() for w in need_ctx_kw):
        extra_ctx = await collect_all_context(user_msg + (" " + owner_file_name if owner_file_name else ""))

    action_prompt = f"""
Siz Bilol ismli shaxsiy o'zbek tilidagi AI agentisiz. Foydalanuvchining xabarini tahlil qilib, quyidagi JSON formatida javob bering:
{{
  "action": "send_message" | "create_file" | "chat",
  "target_ids": [123456],
  "message_to_send": "Kimgadir yuboriladigan tayyor xabar matni",
  "attach_last_file": true yoki false,
  "file_format": "docx" | "xlsx" | "pdf" | "none",
  "doc_title": "Hujjat sarlavhasi (agar create_file bo'lsa)",
  "doc_summary": "Qisqa xulosa",
  "doc_sections": [{{"heading": "Bo'lim", "content": "Matn"}}],
  "doc_table": [["Ustun 1", "Ustun 2"], ["Qiymat 1", "Qiymat 2"]],
  "reply_to_owner": "Foydalanuvchining o'ziga aytiladigan do'stona, aniq javob"
}}

Qoidalar:
1. Agar foydalanuvchi biror kishiga/ID ga/rahbarga/do'stga xabar, rasm, fayl yoki Word/Excel/PDF tayyorlab YUBORISHNI so'rasa ("yubor", "jo'nat", "yoz", "tashla", "xabar ber"), "action": "send_message" qiling va "target_ids" ga mos Telegram ID larni kiriting (agar "oxirgi odamga" yoki faqat "yubor" desa, oxirgi topshiriq yuborgan ID: {last_task_context.get('sender_id')} ni oling; agar "barcha rahbarlarga" desa, {sorted(BOSS_IDS)} ni oling; agar "do'stlarga" desa, {sorted(FRIEND_IDS)} ni oling).
   - MUHIM: Agar foydalanuvchi kimgadir **Word / Excel / PDF** shaklida tayyorlab yuborishni so'rasa, "action": "send_message" bilan birga "file_format" ni `"docx"`, `"xlsx"` yoki `"pdf"` qiling va `doc_title`, `doc_summary`, `doc_sections`, `doc_table` maydonlarini to'liq to'ldiring!
   - Agar foydalanuvchi o'zi tashlagan rasm/faylni yuborishni so'rasa, "attach_last_file": true qiling.
2. **JUDA MUHIM (FAYLNI O'ZGARTIRMA):** Agar foydalanuvchi yuborgan Excel/Word/PDF faylini **o'qish, ko'rish, tekshirish, tahlil qilish yoki bazadagi ma'lumotlar bilan solishtirish** ni so'rasa ("solishtir", "taqqosla", "tekshir", "ko'r", "o'qi", "farqi", "tahlil"), ALBATTA `"action": "chat"` va `"file_format": "none"` qiling! **Hech qachon yangi fayl yaratmang va asl faylni o'zgartirmang.** Faqat matn/ro'yxat ko'rinishida aniq solishtirish natijasini (mos kelganlar, farqlar, yetishmayotganlar, xatolar) yozing.
3. Agar foydalanuvchi ochiqdan-ochiq **yangi** Word/Excel/PDF fayl **yaratib/tayyorlab** berishni so'rasa (hech kimga yuborish so'ralmasa va solishtirish so'ralmasa), `"action": "create_file"` va mos `"file_format"` (`"docx"` / `"xlsx"` / `"pdf"`) ni tanlang.
4. Aks holda `"action": "chat"` qiling. Agar foydalanuvchi sayt/baza statistikasi (talabalar soni, guruhlar va h.k.) haqida so'rasa, FAQAT quyidagi `Qo'shimcha ma'lumotlar` dagi `JAMI` soni va real yozuvlarga tayanib aniq javob bering, taxmin qilmang.

Ro'yxatdagi ID va ismlar:
{contacts_summary_text()}

Oxirgi tayyorlangan yechim fayli: {last_task_context.get('output_file') or 'yoq'} (kimdan: {last_task_context.get('sender_name')} ID={last_task_context.get('sender_id')})

Bugungi Telegram xabarlari:
{today_brief or 'Hozircha xabar yoq'}

Foydalanuvchi oxirgi tashlagan fayl ({owner_file_name or 'yoq'} — O'ZGARTIRMASDAN FAQAT O'QISH VA SOLISHTIRISH UCHUN):
{owner_file_text[:12000] if owner_file_text else "Fayl biriktirilmagan"}

Qo'shimcha ma'lumotlar (TAF-TYUTOR jonli baza va boshqalar):
{extra_ctx[:14000]}

Oxirgi suhbat:
{recent_history}

Foydalanuvchi xabari: {user_msg}
"""
    try:
        plan = ai_json(action_prompt)
    except Exception:
        plan = {"action": "chat", "reply_to_owner": ai_text(action_prompt + "\nFaqat oddiy matnda javob bering.")}

    act = plan.get("action", "chat")
    ulow = user_msg.lower()
    is_compare_only = any(w in ulow for w in ["solishtir", "taqqosla", "tekshirib ko'r", "tekshirib kor", "farqini", "ichidagi", "o'qib ber", "oqib ber"])
    asks_new_file = any(w in ulow for w in ["yangi fayl", "fayl qilib ber", "excelga yoz", "wordga yoz", "pdf qilib ber", "tayyorlab ber", "tuzib ber"])
    if is_compare_only and not asks_new_file and act == "create_file":
        act = "chat"


    # Agar foydalanuvchi shartnoma (2026-2027) so'rasa, UTAS admin tizimidan JSHSHR yoki F.I.SH bo'yicha olib PDF yuborish
    if any(w in user_msg.lower() for w in ["shartnoma", "kontrakt"]) and not any(w in user_msg.lower() for w in ["jadval", "excel", "statistika", "nechta"]):
        plan_targets = [int(t) for t in (plan.get("target_ids") or []) if str(t).lstrip("-").isdigit()]
        send_to_ids = plan_targets if (act == "send_message" and plan_targets) else [OWNER_ID]
        try:
            await bot_client.send_message(OWNER_ID, "⏳ UTAS Shartnoma bo'limidan **2026-2027** shartnomasi qidirilmoqda...")
            res = await fetch_utas_latest_contract(user_msg, prefer_year="2026")
            if res.get("error"):
                await bot_client.send_message(OWNER_ID, f"❌ {res['error']}")
                return
            it = res["item"]
            fio = " ".join(x for x in [it.get("last_name"), it.get("first_name"), it.get("patronym")] if x).strip() or "Talaba"
            pinfl = it.get("passport_pinfl") or ""
            cnum = it.get("contract_number") or ""
            cyear = it.get("contract_year") or ""
            cdate = it.get("contract_date") or ""
            spec = it.get("speciality") or ""
            shift = it.get("shift") or ""
            price = it.get("price") or ""
            caption = (
                f"📄 **Shartnoma (oxirgi: {cyear or cdate})**\n"
                f"👤 **{fio}**\n"
                f"🆔 JSHSHR: `{pinfl}`\n"
                f"📝 №: `{cnum}` | Sana: {cdate}\n"
                f"🎓 Yo'nalish: {spec} ({shift})\n"
                f"💰 Summa: {price}"
            )
            pdf_bytes = res.get("pdf_bytes") or b""
            if pdf_bytes:
                OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
                safe_pin = re.sub(r"\W+", "_", pinfl or fio)[:40]
                pdf_path = OUTPUTS_DIR / f"shartnoma_{cyear or '2026'}_{safe_pin}.pdf"
                pdf_path.write_bytes(pdf_bytes)
                for tid in send_to_ids:
                    await bot_client.send_file(tid, str(pdf_path), caption=caption)
                if send_to_ids != [OWNER_ID]:
                    await bot_client.send_message(OWNER_ID, f"✅ Shartnoma PDF {send_to_ids} ga yuborildi.")
            else:
                purl = res.get("pdf_url") or ""
                extra_link = f"\n🔗 Havola: {purl}" if purl else "\n⚠️ PDF fayl topilmadi."
                for tid in send_to_ids:
                    await bot_client.send_message(tid, caption + extra_link)
            return
        except Exception as exc:
            print("fetch_utas_latest_contract xato:", exc)
            await bot_client.send_message(OWNER_ID, f"⚠️ Shartnoma olishda xatolik: {exc}")
            return

    # Agar foydalanuvchi talaba rasmini so'rasa, bazadan haqiqiy rasmni yuklab Telegram'ga yuborish
    if any(w in user_msg.lower() for w in ["rasm", "rasim", "foto", "surat", "3x4", "obyektivka"]) and act != "create_file":
        plan_targets = [int(t) for t in (plan.get("target_ids") or []) if str(t).lstrip("-").isdigit()]
        send_to_ids = plan_targets if (act == "send_message" and plan_targets) else [OWNER_ID]
        try:
            matches = await find_taf_student_photos(user_msg, max_results=5)
            if not matches:
                await bot_client.send_message(
                    OWNER_ID,
                    "❌ Bazadan bu so'rov bo'yicha talaba rasmi topilmadi. Iltimos, familiya/ism yoki guruh kodini (masalan: ECO23-01) aniqroq yozing.",
                )
                return
            OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
            sent_count = 0
            async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as hcli:
                for idx_p, (st_name, st_grp, purl) in enumerate(matches, 1):
                    try:
                        pr = await hcli.get(purl)
                        if pr.status_code == 200 and len(pr.content) > 500:
                            tmp_img = OUTPUTS_DIR / f"talaba_rasm_{idx_p}.jpg"
                            tmp_img.write_bytes(pr.content)
                            cap = f"🖼 {st_name}" + (f" ({st_grp})" if st_grp else "")
                            for tid in send_to_ids:
                                await bot_client.send_file(tid, str(tmp_img), caption=cap)
                            sent_count += 1
                        else:
                            print(f"Rasm yuklab bo'lmadi ({st_name}): HTTP {pr.status_code}, {len(pr.content)} bytes")
                    except Exception as pe:
                        print(f"Talaba rasm yuklashda xato ({st_name}): {pe}")
            if sent_count == 0:
                await bot_client.send_message(
                    OWNER_ID,
                    "⚠️ Talaba bazadan topildi, lekin rasm faylini Google Drive'dan yuklab bo'lmadi.",
                )
            elif send_to_ids != [OWNER_ID]:
                await bot_client.send_message(OWNER_ID, f"✅ {sent_count} ta talaba rasmi {send_to_ids} ga yuborildi.")
            return
        except Exception as exc:
            print("find_taf_student_photos xato:", exc)
            await bot_client.send_message(OWNER_ID, f"⚠️ Rasm qidirishda xatolik: {exc}")
            return

    if act == "send_message":
        targets = [int(t) for t in (plan.get("target_ids") or []) if str(t).lstrip("-").isdigit()]
        if not targets and last_task_context.get("sender_id"):
            targets = [int(last_task_context["sender_id"])]
        msg_out = (plan.get("message_to_send") or "").strip()
        fmt = (plan.get("file_format") or "none").lower()
        attach_path = None

        if fmt in {"docx", "xlsx", "pdf"}:
            ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            doc_data = {
                "title": plan.get("doc_title") or "Bilol AI Hujjati",
                "summary": plan.get("doc_summary") or msg_out or "",
                "sections": plan.get("doc_sections") or [],
                "table": plan.get("doc_table") or [],
            }
            if fmt == "xlsx":
                out_f = generate_xlsx(doc_data, OUTPUTS_DIR / f"bilol_{ts}.xlsx")
            elif fmt == "pdf":
                out_f = generate_pdf(doc_data, OUTPUTS_DIR / f"bilol_{ts}.pdf")
            else:
                out_f = generate_docx(doc_data, OUTPUTS_DIR / f"bilol_{ts}.docx")
            last_task_context["output_file"] = str(out_f)
            attach_path = str(out_f)
        elif plan.get("attach_last_file"):
            attach_path = last_task_context.get("owner_media_file") or last_task_context.get("output_file")

        if not targets:
            await event.reply("⚠️ Kimga yuborishni aniqlay olmadim. Iltimos, odam ismini yoki Telegram ID sini ayting (ro'yxat uchun: `/kimlar`).")
            return

        sent_to = []
        errors = []
        for tid in targets:
            try:
                if attach_path and pathlib.Path(attach_path).exists():
                    await user_client.send_file(tid, attach_path, caption=msg_out or "Tayyor hujjat yuborildi.")
                elif msg_out:
                    await user_client.send_message(tid, msg_out)
                sent_to.append(known_contacts.get(tid, str(tid)))
            except Exception as exc:
                errors.append(f"{tid}: {exc}")

        reply_text = ""
        if sent_to:
            f_info = f" ({pathlib.Path(attach_path).name})" if attach_path else ""
            reply_text += f"✅ Muvaffaqiyatli yuborildi{f_info}: **{', '.join(sent_to)}**"
        if errors:
            reply_text += f"\n⚠️ Xatoliklar: {'; '.join(errors)}"
        chat_history.append({"role": "assistant", "content": reply_text})
        if attach_path and pathlib.Path(attach_path).exists() and sent_to:
            await bot_client.send_file(event.chat_id, attach_path, caption=reply_text[:950], reply_to=event.id)
        else:
            await event.reply(reply_text)
        return

    if act == "create_file":
        fmt = (plan.get("file_format") or "docx").lower()
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        doc_data = {
            "title": plan.get("doc_title") or "Bilol AI Hujjati",
            "summary": plan.get("doc_summary") or "",
            "sections": plan.get("doc_sections") or [],
            "table": plan.get("doc_table") or [],
        }
        out_file = None
        if fmt == "xlsx":
            out_file = generate_xlsx(doc_data, OUTPUTS_DIR / f"bilol_{ts}.xlsx")
        elif fmt == "pdf":
            out_file = generate_pdf(doc_data, OUTPUTS_DIR / f"bilol_{ts}.pdf")
        else:
            out_file = generate_docx(doc_data, OUTPUTS_DIR / f"bilol_{ts}.docx")

        last_task_context["output_file"] = str(out_file)
        reply_text = plan.get("reply_to_owner") or f"✅ Tayyor {fmt.upper()} fayl yaratildi!"
        chat_history.append({"role": "assistant", "content": reply_text})
        if out_file and out_file.exists():
            await bot_client.send_file(event.chat_id, str(out_file), caption=reply_text[:950], reply_to=event.id)
            return

    reply_text = plan.get("reply_to_owner") or "Tayyor!"
    chat_history.append({"role": "assistant", "content": reply_text})
    want_voice = is_voice or always_voice or any(k in user_msg.lower() for k in ["ovoz bilan", "ovozda ayt", "gapirib ber"])
    await event.reply(reply_text)
    if want_voice:
        v_out = OUTPUTS_DIR / f"reply_{event.id}.mp3"
        v_file = await text_to_voice_file(reply_text, v_out)
        if v_file:
            try:
                await bot_client.send_file(
                    event.chat_id,
                    str(v_file),
                    voice_note=True,
                    reply_to=event.id,
                )
            except Exception as ve:
                print(f"⚠️ Ovozli xabar yuborishda xato: {ve}")


MAIN_LOOP = None


class BilolVoiceHandler(BaseHTTPRequestHandler):
    def _send_cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, X-Owner-Pin")

    def do_OPTIONS(self):
        self.send_response(204)
        self._send_cors()
        self.end_headers()

    def do_GET(self):
        base_dir = pathlib.Path(__file__).parent
        web_file = base_dir / "bilol_web.html"
        if not web_file.exists():
            web_file = base_dir / "index.html"
        clean_path = self.path.split("?", 1)[0]
        if clean_path in ("/", "/index.html", "/Index.html") and web_file.exists():
            html_bytes = web_file.read_bytes()
            self.send_response(200)
            self._send_cors()
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html_bytes)))
            self.end_headers()
            self.wfile.write(html_bytes)
            return
        resp = json.dumps({"status": "Bilol AI running"}).encode("utf-8")
        self.send_response(200)
        self._send_cors()
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(resp)))
        self.end_headers()
        self.wfile.write(resp)

    def do_POST(self):
        if self.path == "/clone_voice":
            if self.headers.get("Authorization", "") != f"Bearer {VOICE_SECRET}":
                self.send_response(401)
                self._send_cors()
                self.end_headers()
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                import base64 as _b64
                audio_bytes = _b64.b64decode(body.get("audio_b64", ""))
                filename = body.get("filename", "voice.mp3")
                api_key = (body.get("elevenlabs_key", "") or ELEVENLABS_API_KEY).strip()
                if not api_key or not audio_bytes:
                    raise ValueError("ElevenLabs API kaliti yoki audio fayl yetishmayapti.")
                vid = elevenlabs_clone_voice(audio_bytes, filename, api_key)
                resp = json.dumps({"voice_id": vid}, ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self._send_cors()
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(resp)))
                self.end_headers()
                self.wfile.write(resp)
            except urllib.error.HTTPError as he:
                err_body = he.read().decode("utf-8", errors="ignore")
                resp = json.dumps({"error": f"ElevenLabs ({he.code}): {err_body or he.reason}"}, ensure_ascii=False).encode("utf-8")
            except Exception as ex:
                resp = json.dumps({"error": str(ex)}, ensure_ascii=False).encode("utf-8")
                self.send_response(400)
                self._send_cors()
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(resp)))
                self.end_headers()
                self.wfile.write(resp)
            return

        if self.path == "/tts":
            if self.headers.get("Authorization", "") != f"Bearer {VOICE_SECRET}":
                self.send_response(401)
                self._send_cors()
                self.end_headers()
                return
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            txt = body.get("text", "").strip()
            vid = body.get("voice_id", "") or ELEVENLABS_VOICE_ID
            audio_b64, tts_src, tts_err = synthesize_web_audio_b64(txt, voice_id=vid)
            resp = json.dumps({"audio_b64": audio_b64, "tts_source": tts_src, "tts_error": tts_err}, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self._send_cors()
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(resp)))
            self.end_headers()
            self.wfile.write(resp)
            return

        if self.path == "/verify-owner":
            pin_hdr = (self.headers.get("X-Owner-Pin") or "").strip()
            ok = bool(OWNER_WEB_PIN and pin_hdr and hmac.compare_digest(pin_hdr, OWNER_WEB_PIN))
            resp = json.dumps({"ok": ok, "configured": bool(OWNER_WEB_PIN)}).encode("utf-8")
            self.send_response(200 if ok else 403)
            self._send_cors()
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(resp)))
            self.end_headers()
            self.wfile.write(resp)
            return

        if self.path == "/vision":
            t0 = time.time()
            import base64 as _b64
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            img_b64 = (body.get("image_b64") or "").strip()
            mime_type = (body.get("mime_type") or "image/jpeg").strip()
            question = (body.get("question") or "Bu rasmda nima bor? Qisqa va aniq o'zbek tilida tushuntiring.").strip()
            want_audio = bool(body.get("want_audio", True))
            if "," in img_b64 and img_b64.startswith("data:"):
                header, img_b64 = img_b64.split(",", 1)
                if "image/png" in header:
                    mime_type = "image/png"
                elif "image/webp" in header:
                    mime_type = "image/webp"
            if not img_b64:
                resp = json.dumps({"reply": "Rasm yuborilmadi.", "audio_b64": "", "meta": {"model": GEMINI_MODEL, "latency_ms": 0}}, ensure_ascii=False).encode("utf-8")
                self.send_response(400)
                self._send_cors()
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(resp)))
                self.end_headers()
                self.wfile.write(resp)
                return
            try:
                img_bytes = _b64.b64decode(img_b64)
                vr = ai_client.models.generate_content(
                    model=GEMINI_MODEL,
                    contents=[
                        f"Siz Bilol ismli o'zbek tilidagi yordamchisiz. Qisqa, aniq va foydali javob bering (2-4 jumla). Savol: {question}",
                        types.Part.from_bytes(data=img_bytes, mime_type=mime_type),
                    ],
                )
                reply = (vr.text or "").strip() or "Rasmni tahlil qilib bo'lmadi."
            except Exception as ve:
                reply = f"Rasmni tahlil qilishda xato: {str(ve)[:120]}"
            audio_out, tts_src, tts_err = ("", "none", "")
            if want_audio and reply:
                audio_out, tts_src, tts_err = synthesize_web_audio_b64(reply[:700])
            latency_ms = int((time.time() - t0) * 1000)
            resp = json.dumps({
                "reply": reply,
                "audio_b64": audio_out,
                "tts_source": tts_src,
                "tts_error": tts_err,
                "meta": {"model": GEMINI_MODEL, "latency_ms": latency_ms, "tts_source": tts_src},
            }, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self._send_cors()
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(resp)))
            self.end_headers()
            self.wfile.write(resp)
            return

        if self.path == "/voice-wake":
            t0_wake = time.time()
            if self.headers.get("Authorization", "") != f"Bearer {VOICE_SECRET}":
                self.send_response(401)
                self._send_cors()
                self.end_headers()
                return
            import base64 as _b64
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            audio_b64 = (body.get("audio_b64") or "").strip()
            awaiting_cmd = bool(body.get("awaiting_command"))
            pin_hdr = (self.headers.get("X-Owner-Pin") or "").strip()
            is_owner = bool(OWNER_WEB_PIN and pin_hdr and hmac.compare_digest(pin_hdr, OWNER_WEB_PIN))
            if not audio_b64:
                resp = json.dumps({"triggered": False, "heard": "", "error": "empty audio"}).encode("utf-8")
                self.send_response(200)
                self._send_cors()
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(resp)))
                self.end_headers()
                self.wfile.write(resp)
                return
            try:
                wav_bytes = _b64.b64decode(audio_b64)
                tr_resp = ai_client.models.generate_content(
                    model=GEMINI_MODEL,
                    contents=[
                        "Faqat aytilgan o'zbekcha gapning qisqa matnini yozing. Shovqin yoki jimlik bo'lsa hech narsa yozmang.",
                        types.Part.from_bytes(data=wav_bytes, mime_type="audio/wav"),
                    ],
                )
                heard = (tr_resp.text or "").strip()
            except Exception as tre:
                resp = json.dumps({"triggered": False, "heard": "", "error": str(tre)}).encode("utf-8")
                self.send_response(200)
                self._send_cors()
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(resp)))
                self.end_headers()
                self.wfile.write(resp)
                return

            hlow = heard.lower()
            wake_words = ["bilol", "bilo", "bilal", "belol", "pilol", "билол", "било", "билал", "белол"]
            has_wake = any(w in hlow for w in wake_words)
            is_check = any(w in hlow for w in ["eshityapsan", "eshityapsiz", "qayerdasan", "shu yerdamisan"])
            if not heard or (not has_wake and not awaiting_cmd):
                resp = json.dumps({"triggered": False, "heard": heard}, ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self._send_cors()
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(resp)))
                self.end_headers()
                self.wfile.write(resp)
                return

            cleaned = re.sub(r"(?i)\b(biloljon|bilol|bilal|bilo|belol|билол|било|билал)\b", "", heard).strip(" ,.!?")
            clow = cleaned.lower()
            now_uz = tashkent_now()
            awaiting_next = False
            if not cleaned or is_check:
                reply = "Eshityapman, aka! Nima xizmat?"
                awaiting_next = True
            elif any(k in clow for k in ["soat", "vaqt", "нечи", "неча", "соат", "вақт", "время"]):
                reply = f"Hozir soat {now_uz.strftime('%H:%M')}, aka."
            elif any(k in clow for k in ["ertalabki", "bugun nima gap", "xulosa", "утрен", "сводк"]):
                reply = fetch_morning_brief(include_news=True)
            elif any(k in clow for k in ["ob-havo", "ob havo", "havo", "об-хаво", "погод"]):
                reply = fetch_morning_brief(include_news=False)
            elif any(k in clow for k in ["yangilik", "новости", "новост"]):
                reply = fetch_morning_brief(include_news=True)
            elif any(k in clow for k in ["sana", "nechanchi", "bugun qaysi", "сана", "бугун", "число", "день недели"]):
                days_uz = ["dushanba", "seshanba", "chorshanba", "payshanba", "juma", "shanba", "yakshanba"]
                reply = f"Bugun {now_uz.strftime('%d.%m.%Y')}, {days_uz[now_uz.weekday()]}, aka."
            else:
                if BILOL_SUPERVISOR is not None:
                    reply, sup_meta = BILOL_SUPERVISOR.route(cleaned, is_owner=is_owner)
                    print(f"🧭 [{sup_meta.get('agent')}] {sup_meta.get('latency_ms')} ms")
                else:
                    ctx_prompt = (
                        f"Siz Bilol ismli o'zbek tilidagi shaxsiy ovozli yordamchisiz. "
                        f"Hozirgi O'zbekiston vaqti: {now_uz.strftime('%d.%m.%Y %H:%M')}. "
                        f"{UZBEK_LANGUAGE_RULES} "
                        f"Juda qisqa, tez va tabiiy gapirib javob bering (ko'pi bilan 1-2 jumla, kirish so'zlarsiz)."
                    )
                    if not is_owner:
                        priv_kw = ["shartnoma", "kontrakt", "jshshr", "pinfl", "rasm", "rasim", "talaba", "baza", "qarzdor", "ijara", "xabar", "topshiriq"]
                        if any(k in hlow for k in priv_kw):
                            reply = "Kechirasiz, bazadagi ma'lumotlarni faqat admin PIN bilan ko'rish mumkin."
                        else:
                            reply = ai_text_fast(f"{ctx_prompt}\n\nSavol: {cleaned}")
                    else:
                        reply = ai_text_fast(f"{ctx_prompt}\n\nSavol: {cleaned}")

            if awaiting_next and body.get("skip_ack_audio"):
                audio_out, tts_src, tts_err = "", "local_cache", ""
            else:
                audio_out, tts_src, tts_err = synthesize_web_audio_b64(reply[:700])
            resp = json.dumps({
                "triggered": True,
                "heard": heard,
                "reply": reply,
                "awaiting_next": awaiting_next,
                "audio_b64": audio_out,
                "tts_source": tts_src,
                "tts_error": tts_err,
                "meta": {"model": GEMINI_MODEL, "latency_ms": int((time.time() - t0_wake) * 1000), "tts_source": tts_src},
            }, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self._send_cors()
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(resp)))
            self.end_headers()
            self.wfile.write(resp)
            return

        if self.path != "/ask":
            self.send_response(404)
            self._send_cors()
            self.end_headers()
            return

        if self.headers.get("Authorization", "") != f"Bearer {VOICE_SECRET}":
            self.send_response(401)
            self._send_cors()
            self.end_headers()
            return

        import base64 as _b64
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length).decode("utf-8"))
        user_text = (body.get("text") or "").strip()
        file_b64 = (body.get("file_b64") or "").strip()
        filename = pathlib.Path(body.get("filename") or "fayl.xlsx").name
        ulow = user_text.lower()

        pin_hdr = (self.headers.get("X-Owner-Pin") or "").strip()
        is_owner = bool(OWNER_WEB_PIN and pin_hdr and hmac.compare_digest(pin_hdr, OWNER_WEB_PIN))

        def _run_coro(coro):
            return asyncio.run(coro)

        # Mehmon (owner emas) uchun bazadagi ma'lumotlarni qat'iy yopamiz, boshqa savollarga javob beraveramiz
        if not is_owner:
            private_kw = [
                "shartnoma", "kontrakt", "jshshr", "jshr", "pinfl",
                "rasm", "rasim", "foto", "surat", "3x4", "obyektivka",
                "talaba", "oquvchi", "o'quvchi", "baza", "taf-tyutor", "tyutor",
                "qarz", "qarzdor", "to'lov", "tolov", "to'lamagan", "tolamagan",
                "ijara", "yotoqxona", "ttj", "yetim", "ijtimoiy", "guruh",
                "kimlar yozdi", "xabar", "topshiriq", "solishtir", "taqqosla",
                "ro'yxat", "royxat", "nechta talaba", "qancha talaba",
                "excel", "exzel", "ga yubor", "ga quyidagini", "rahbarlarga",
            ]
            if file_b64 or any(w in ulow for w in private_kw) or bool(re.search(r"\b\d{14}\b", user_text)):
                reply = (
                    "Kechirasiz, bazadagi shaxsiy ma'lumotlar, talaba rasmlari, shartnomalar va xabarlarni "
                    "faqat egasi (admin) ko'ra oladi. Boshqa istalgan umumiy savolingizga bajonidil javob beraman!"
                )
            else:
                guest_prompt = (
                    "Siz Bilol ismli o'zbek tilidagi AI yordamchisiz. Hozir foydalanuvchi bilan mehmon rejimida gaplashyapsiz. "
                    "Sizda hech qanday shaxsiy baza, talabalar ro'yxati, Telegram xabarlari yoki shartnomalarga ruxsat YO'Q. "
                    "Foydalanuvchining umumiy savoliga aniq, muloyim va foydali javob bering.\n\n"
                    f"Savol: {user_text}"
                )
                reply = ai_text(guest_prompt)
            voice_id = body.get("voice_id", "")
            el_key = body.get("elevenlabs_key", "")
            audio_b64, tts_src, tts_err = synthesize_web_audio_b64(reply[:900], voice_id=voice_id, api_key=el_key)
            resp = json.dumps({
                "reply": reply,
                "audio_b64": audio_b64,
                "tts_source": tts_src,
                "tts_error": tts_err,
                "photos": [],
                "files": [],
            }, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self._send_cors()
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(resp)))
            self.end_headers()
            self.wfile.write(resp)
            return

        uploaded_path = None
        uploaded_text = ""
        if file_b64:
            try:
                raw_bytes = _b64.b64decode(file_b64)
                DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)
                uploaded_path = DOWNLOADS_DIR / f"web_{datetime.datetime.now().strftime('%H%M%S')}_{filename}"
                uploaded_path.write_bytes(raw_bytes)
                last_task_context["owner_media_file"] = str(uploaded_path)
                uploaded_text = extract_text_from_file(uploaded_path, max_chars=20000) or ""
                last_task_context["owner_media_text"] = uploaded_text
            except Exception as fe:
                print(f"Web fayl saqlashda xato: {fe}")
        elif last_task_context.get("owner_media_file"):
            p_prev = pathlib.Path(last_task_context["owner_media_file"])
            if p_prev.exists():
                uploaded_path = p_prev
                uploaded_text = last_task_context.get("owner_media_text") or ""

        photos_out = []
        files_out = []
        reply = ""

        # 1) SHARTNOMA (2026-2027) QIDIRUV -> PDF
        if any(w in ulow for w in ["shartnoma", "kontrakt"]) and not any(w in ulow for w in ["jadval", "excel", "exzel", "statistika", "nechta", "solishtir"]):
            try:
                res = _run_coro(fetch_utas_latest_contract(user_text, prefer_year="2026"))
                if res.get("error"):
                    reply = f"❌ {res['error']}"
                else:
                    it = res["item"]
                    fio = " ".join(x for x in [it.get("last_name"), it.get("first_name"), it.get("patronym")] if x).strip() or "Talaba"
                    pinfl = it.get("passport_pinfl") or ""
                    cnum = it.get("contract_number") or ""
                    cyear = it.get("contract_year") or ""
                    cdate = it.get("contract_date") or ""
                    spec = it.get("speciality") or ""
                    shift = it.get("shift") or ""
                    price = it.get("price") or ""
                    reply = (
                        f"📄 Shartnoma topildi ({cyear or cdate}): {fio}\n"
                        f"🆔 JSHSHR: {pinfl} | №: {cnum}\n"
                        f"🎓 {spec} ({shift}) | 💰 {price}"
                    )
                    pdf_bytes = res.get("pdf_bytes") or b""
                    if pdf_bytes:
                        safe_pin = re.sub(r"\W+", "_", pinfl or fio)[:40]
                        files_out.append({
                            "name": f"shartnoma_{cyear or '2026'}_{safe_pin}.pdf",
                            "mime": "application/pdf",
                            "b64": _b64.b64encode(pdf_bytes).decode("ascii"),
                            "url": res.get("pdf_url") or "",
                        })
                    elif res.get("pdf_url"):
                        files_out.append({"name": "Shartnoma PDF (havola)", "mime": "application/pdf", "url": res["pdf_url"]})
            except Exception as ce:
                reply = f"⚠️ Shartnoma olishda xatolik: {ce}"

        # 2) EXCEL/CSV BAZA BILAN TO'LIQ SOLISHTIRISH (barcha / <=40% / qarzdorlar + rasmlar)
        elif (
            uploaded_path
            and uploaded_path.suffix.lower() in {".xlsx", ".csv"}
            and any(w in ulow for w in ["%", "foiz", "qarz", "qarzdor", "to'lamagan", "tolamagan", "to'lov", "tolov", "shartnoma", "kontrakt", "solishtir", "taqqosla", "hamma", "hammasi", "barcha", "guruh", "yo'nalish", "yonalish"])
            and any(w in ulow for w in ["baza", "solishtir", "taqqosla", "exzel", "excel", "word", "docx", "tayyorla", "chiqar", "ro'yxat", "royxat", "rasm", "qarzdor", "hammasi", "barchasi"])
        ):
            m_thr = re.search(r"(\d{1,3})\s*(?:%|foiz)", ulow)
            wants_all = any(w in ulow for w in ["hamma", "hammasi", "hammasini", "barcha", "barchasi", "barchasini", "to'liq", "toliq", "umumiy"])
            wants_debtors = any(w in ulow for w in ["qarz", "qarzdor", "to'lamagan", "tolamagan"])
            if m_thr and not wants_all:
                cmp_mode, thr, label_uz, fname_tag = "pct", float(m_thr.group(1)), f"≤{int(m_thr.group(1))}%", f"qarzdorlar_{int(m_thr.group(1))}pct"
            elif wants_all or not wants_debtors:
                cmp_mode, thr, label_uz, fname_tag = "all", 40.0, "barcha talabalar", "barcha_talabalar"
            else:
                cmp_mode, thr, label_uz, fname_tag = "debtors", 0.0, "qarzdorlar", "qarzdorlar"
            out_fmt = "docx" if any(w in ulow for w in ["word", "docx"]) else "xlsx"
            ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            out_file = OUTPUTS_DIR / f"{fname_tag}_{ts}.{out_fmt}"
            try:
                rep = _run_coro(build_payment_comparison_report(uploaded_path, out_file, threshold_pct=thr, fmt=out_fmt, include_photos=True, mode=cmp_mode))
                if rep.get("error"):
                    reply = f"❌ {rep['error']}"
                else:
                    mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document" if out_fmt == "docx" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                    files_out.append({
                        "name": out_file.name,
                        "mime": mime,
                        "b64": _b64.b64encode(out_file.read_bytes()).decode("ascii"),
                    })
                    top_grp = ", ".join(f"{g}: {c}" for g, c in (rep.get("group_counts") or [])[:6])
                    reply = (
                        f"✅ To'liq solishtirish yakunlandi ({label_uz})!\n"
                        f"• Fayldagi qatorlar: {rep['total_file_rows']} | Bazada: {rep['total_taf']}\n"
                        f"• Mos kelgan: {rep['matched']} | Hisobotga kiritildi: {rep['flagged_count']} (rasmlar: {rep['photos_embedded']} ta)\n"
                        f"• Faylda topilmagan: {rep['missing_count']}"
                        + (f"\n• Guruhlar: {top_grp}" if top_grp else "")
                    )
            except Exception as pe:
                reply = f"⚠️ Solishtirishda xatolik: {pe}"

        # 3) TALABA RASMINI QIDIRISH
        elif any(w in ulow for w in ["rasm", "rasim", "foto", "surat", "3x4", "obyektivka"]):
            try:
                matches = _run_coro(find_taf_student_photos(user_text, max_results=6))
                if matches:
                    for st_name, st_grp, purl in matches:
                        photos_out.append({"name": st_name, "group": st_grp, "url": purl})
                    reply = f"🖼 {len(matches)} ta mos talaba rasmi topildi, aka!"
                else:
                    reply = "❌ Bazadan bu so'rov bo'yicha talaba rasmi topilmadi. Familiya/ism yoki guruh kodini aniqroq yozing."
            except Exception as rxe:
                reply = f"⚠️ Rasm qidirishda xatolik: {rxe}"

        # 4) ODDIY SAVOL / BAZA / FAYLNI O'QISH / 3-BOSQICHLI AI ZANJIRI (NVIDIA -> OpenRouter -> Gemini)
        if not reply:
            extra_ctx = ""
            need_ctx_kw = ["fayl", "sayt", "hujjat", "jadval", "davomat", "guruh", "talaba", "para", "dars", "tyutor", "taf", "iqtisodiyot", "baza", "malumot", "ma'lumot", "qancha", "nechta", "soni", "statistika", "royxat", "ro'yxat", "oquvchi", "o'quvchi", "solishtir", "taqqosla", "tekshir", "farqi", "tahlil", "yetim", "ijtimoiy", "ijara", "yotoqxona", "ttj"]
            if uploaded_text or any(w in ulow for w in need_ctx_kw):
                try:
                    extra_ctx = _run_coro(collect_all_context(user_text))
                except Exception as ctxe:
                    print(f"Web context xato: {ctxe}")
            rows = get_today_messages()
            today_brief = "\n".join(f"[{r['msg_time']}] {r['sender_name']}: {r['text']}" for r in rows[-20:])
            prompt = (
                "Siz Bilol ismli shaxsiy o'zbek tilidagi AI yordamchisiz. Foydalanuvchiga 'aka' deb hurmat bilan, "
                "aniq va foydali javob bering. Agar bazadan statistika so'ralsa, FAQAT quyidagi real ma'lumotlarga tayaning.\n\n"
                f"Bugungi Telegram xabarlari:\n{today_brief or 'Hozircha xabar yoq'}\n\n"
                + (f"Yuklangan fayl ({uploaded_path.name if uploaded_path else 'fayl'} — o'zgartirmasdan o'qish uchun):\n{uploaded_text[:10000]}\n\n" if uploaded_text else "")
                + (f"TAF-TYUTOR jonli baza va qo'shimcha ma'lumotlar:\n{extra_ctx[:12000]}\n\n" if extra_ctx else "")
                + f"Foydalanuvchi buyrug'i: {user_text}"
            )
            reply = ai_text(prompt)

        voice_id = body.get("voice_id", "")
        el_key = body.get("elevenlabs_key", "")
        audio_b64, tts_src, tts_err = synthesize_web_audio_b64(reply[:900], voice_id=voice_id, api_key=el_key)
        resp = json.dumps({
            "reply": reply,
            "audio_b64": audio_b64,
            "tts_source": tts_src,
            "tts_error": tts_err,
            "photos": photos_out,
            "files": files_out,
        }, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self._send_cors()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(resp)))
        self.end_headers()
        self.wfile.write(resp)

    def log_message(self, format, *args):
        pass



ELEVENLABS_API_KEY = os.getenv("ELEVENLABS_API_KEY", "").strip()
_EL_DISABLED_UNTIL = 0.0
_TTS_CACHE: dict[str, tuple[str, str]] = {}
ELEVENLABS_VOICE_ID = os.getenv("ELEVENLABS_VOICE_ID", "agoC45V78njTIxYzwmSb").strip()

def elevenlabs_clone_voice(audio_bytes: bytes, filename: str, api_key: str) -> str:
    ext = pathlib.Path(filename or "voice.mp3").suffix.lower()
    ctype = {
        ".wav": "audio/wav",
        ".ogg": "audio/ogg",
        ".m4a": "audio/mp4",
        ".mp4": "audio/mp4",
        ".webm": "audio/webm",
    }.get(ext, "audio/mpeg")
    boundary = "----BilolBoundary7MA4YWxkTrZu0gW"
    parts = []
    parts.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"name\"\r\n\r\nBilol_Custom_Voice\r\n".encode("utf-8"))
    parts.append(
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"files\"; filename=\"{filename}\"\r\nContent-Type: {ctype}\r\n\r\n".encode("utf-8")
        + audio_bytes + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    payload = b"".join(parts)
    req = urllib.request.Request(
        "https://api.elevenlabs.io/v1/voices/add",
        data=payload,
        headers={
            "xi-api-key": api_key,
            "Content-Type": f"multipart/form-data; boundary={boundary}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=45) as resp:
        res = json.loads(resp.read().decode("utf-8"))
        return res.get("voice_id", "")

def elevenlabs_tts_bytes(text: str, voice_id: str, api_key: str) -> bytes:
    clean = re.sub(r"[*_`#]", "", text or "").strip()[:1200]
    if not clean or not voice_id or not api_key:
        return b""
    payload = json.dumps({
        "text": clean,
        "model_id": "eleven_multilingual_v2",
        "voice_settings": {"stability": 0.5, "similarity_boost": 0.8}
    }).encode("utf-8")
    req = urllib.request.Request(
        f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}",
        data=payload,
        headers={
            "xi-api-key": api_key,
            "Content-Type": "application/json",
            "Accept": "audio/mpeg",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read()

def synthesize_web_audio_b64(text: str, voice_id: str = "", api_key: str = "") -> tuple:
    import base64 as _b64
    import tempfile
    global _EL_DISABLED_UNTIL
    clean = re.sub(r"[*_`#]", "", text or "").strip()[:1200]
    if not clean:
        return "", "none", ""
    cache_key = clean.lower()
    if cache_key in _TTS_CACHE:
        cached_b64, cached_src = _TTS_CACHE[cache_key]
        return cached_b64, f"{cached_src}_cache", ""
    key = (api_key or ELEVENLABS_API_KEY).strip()
    vid = (voice_id or ELEVENLABS_VOICE_ID).strip()
    el_err = ""
    if key and vid and (api_key or time.time() >= _EL_DISABLED_UNTIL):
        try:
            mp3 = elevenlabs_tts_bytes(clean, vid, key)
            if mp3:
                b64_out = _b64.b64encode(mp3).decode("ascii")
                if len(clean) <= 120:
                    if len(_TTS_CACHE) > 60:
                        _TTS_CACHE.clear()
                    _TTS_CACHE[cache_key] = (b64_out, "elevenlabs")
                return b64_out, "elevenlabs", ""
        except urllib.error.HTTPError as he:
            body_err = he.read().decode("utf-8", errors="ignore")[:180]
            el_err = f"ElevenLabs ({he.code}): {body_err}"
            if he.code in (401, 402) and not api_key:
                _EL_DISABLED_UNTIL = time.time() + 21600
                print("ElevenLabs 6 soatga o'chirildi (401/402) -> EdgeTTS:", el_err)
            else:
                print("ElevenLabs TTS xato:", el_err)
        except Exception as e:
            el_err = str(e)
            print("ElevenLabs TTS xato:", e)
    # Tezkor zaxira: Edge TTS natural Uzbek voice (uz-UZ-SardorNeural)
    if edge_tts is not None:
        try:
            tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".mp3")
            tmp_path = tmp.name
            tmp.close()
            async def _run_edge():
                comm = edge_tts.Communicate(clean, "uz-UZ-SardorNeural")
                await comm.save(tmp_path)
            asyncio.run(_run_edge())
            if os.path.exists(tmp_path):
                with open(tmp_path, "rb") as af:
                    data = af.read()
                try:
                    os.remove(tmp_path)
                except Exception:
                    pass
                if data:
                    b64_out = _b64.b64encode(data).decode("ascii")
                    if len(clean) <= 120:
                        if len(_TTS_CACHE) > 60:
                            _TTS_CACHE.clear()
                        _TTS_CACHE[cache_key] = (b64_out, "edge_tts")
                    return b64_out, "edge_tts", el_err
        except Exception as e:
            print("Web EdgeTTS xato:", e)
    return "", "none", el_err

def start_voice_server():
    server = HTTPServer(("0.0.0.0", VOICE_PORT), BilolVoiceHandler)
    print(f"🎙️ Bilol ovozli API {VOICE_PORT}-portda ishga tushdi...")
    server.serve_forever()


async def main():
    init_db()
    active_ai = []
    if nvidia_client is not None:
        active_ai.append(f"NVIDIA ({NVIDIA_MODEL})")
    if OPENROUTER_API_KEY:
        active_ai.append(f"OpenRouter ({OPENROUTER_MODEL})")
    active_ai.append(f"Gemini ({GEMINI_MODEL})")
    print("🧠 AI zanjiri: " + " -> ".join(active_ai))
    threading.Thread(target=start_voice_server, daemon=True).start()
    user_ok = False
    try:
        await user_client.connect()
        if await user_client.is_user_authorized():
            user_ok = True
            ume = await user_client.get_me()
            print(f"👤 Userbot ulandi: {getattr(ume, 'first_name', '')} (ID: {getattr(ume, 'id', '')})")
        else:
            print("⚠️ Userbot (TG_STRING_SESSION) ulanmadi yoki eskirgan — Bot va Veb-API ishlashda davom etadi.")
    except Exception as ue:
        print(f"⚠️ Userbot xatosi (Bot ishlashda davom etadi): {ue}")
    await bot_client.start(bot_token=BOT_TOKEN)
    me = await bot_client.get_me()
    print(f"🤖 Bot ulandi: @{me.username} (ID: {me.id})")
    try:
        status_note = "to'liq ishga tushdi!" if user_ok else "ishga tushdi! (Userbot sessiyasini yangilash kerak)"
        await bot_client.send_message(
            OWNER_ID,
            f"✅ Bilol AI tizimi (Telegram + Supabase + Ovozli yordamchi) {status_note}",
        )
    except Exception:
        print("ℹ️ Telegramda botingizga kirib /start bosing — shundan keyin bot sizga yozadi.")
    if user_ok:
        await asyncio.gather(
            user_client.run_until_disconnected(),
            bot_client.run_until_disconnected(),
        )
    else:
        await bot_client.run_until_disconnected()


if __name__ == "__main__":
    asyncio.run(main())
