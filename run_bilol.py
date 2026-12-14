import asyncio
import datetime
import json
import os
import pathlib
import sqlite3
import threading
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

from generators import generate_docx, generate_pdf, generate_xlsx
from knowledge import (
    extract_text_from_file,
    fetch_supabase_summary,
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
LOCAL_DATA_DIRS = os.getenv("LOCAL_DATA_DIRS", "")
WEBSITE_URLS = os.getenv("WEBSITE_URLS", "")
SUPABASE_URL = os.getenv("SUPABASE_URL", "").rstrip("/")
SUPABASE_ANON_KEY = os.getenv("SUPABASE_ANON_KEY", "")
VOICE_SECRET = os.getenv("BILOL_VOICE_SECRET", "bilol_maxfiy_kalit_123")
VOICE_PORT = int(os.getenv("PORT", os.getenv("BILOL_VOICE_PORT", "8000")))

WORK_DIR = pathlib.Path("agent_workspace")
DOWNLOADS_DIR = WORK_DIR / "downloads"
OUTPUTS_DIR = WORK_DIR / "outputs"
DB_PATH = WORK_DIR / "agent_memory.db"
DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)
OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)

ai_client = genai.Client(api_key=GEMINI_API_KEY)
user_client = (
    TelegramClient(StringSession(TG_STRING_SESSION), API_ID, API_HASH)
    if TG_STRING_SESSION
    else TelegramClient(SESSION_NAME, API_ID, API_HASH)
)
bot_client = TelegramClient("bot_session", API_ID, API_HASH)

chat_history: List[Dict[str, str]] = []
always_voice: bool = False
known_contacts: Dict[int, str] = {}
last_task_context: Dict[str, Any] = {
    "sender_id": None,
    "sender_name": "",
    "output_file": None,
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


def ai_json(prompt: str) -> Dict[str, Any]:
    resp = ai_client.models.generate_content(
        model=GEMINI_MODEL,
        contents=prompt,
        config={"response_mime_type": "application/json"},
    )
    return json.loads(resp.text)


def ai_text(prompt: str) -> str:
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
    if edge_tts is None:
        return None
    clean = re.sub(r"[*_`#>]+", "", text).strip()
    if not clean:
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
    web_ctx, sb_ctx = await asyncio.gather(
        fetch_websites_data(WEBSITE_URLS),
        fetch_supabase_summary(SUPABASE_URL, SUPABASE_ANON_KEY),
    )
    parts = [p for p in [local_ctx, web_ctx, sb_ctx] if p.strip()]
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
Qoida: Agar fayl (Word, Excel, PDF) biriktirilgan bo'lsa, "is_task" ALBATTA true bo'lsin va "requested_format" jadval/hisob-kitob uchun "xlsx", matnli hujjat uchun "docx" bo'lsin.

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
{context_data[:12000]}

Vazifangiz:
1. Kelgan xabar va fayldagi (Word/Excel/PDF) muammoni to'liq tahlil qiling va ANIQ YECHIMINI ishlab chiqing.
2. Tayyor javob va yechimni O'zbek tilida {fmt.upper()} hujjati ko'rinishida tuzing.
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

    if user_msg.lower() ==
