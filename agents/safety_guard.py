"""SafetyGuard: API kalit/parol/PIN himoyasi va o'zbek tili sifat nazoratchisi."""

import os
import re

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

_KNOWN_CALQUE_FIXES = {
    "so'rovsiz": "savolingiz",
    "qurilmaizdagi": "qurilmangizdagi",
    "kodli jadvallig'ini": "24 soatlik formatda",
    "kodli jadvalligini": "24 soatlik formatda",
}

UZBEK_LANGUAGE_RULES = (
    "O'ZBEK TILI QOIDALARI: Faqat sof, tabiiy va grammatik to'g'ri o'zbek tilida javob bering. "
    "Ruscha yoki inglizchadan so'zma-so'z tarjima (kalka) va buzuq so'zlar ishlatmang. "
    "Sinonim so'zlarni kontekstga qarab aniq farqlang: "
    "'jahl' — vaqtinchalik qattiq achchiqlanish/g'azablanish (jahlim chiqdi); "
    "'asab' — ruhiy taranglik, charchoq yoki asabiylashish (asabim buzildi, buni 'jahl' bilan adashtirmang); "
    "'g'azab' — juda kuchli, chuqur norozilik; "
    "'xafa' — ko'ngli og'rish, ranjish; "
    "'vaqt' — soat/muddat, 'payt' — lahza/fursat, 'zamon' — davr. "
    "Qisqa, samimiy va tushunarli gapiring."
)


class SafetyGuard:
    name = "safety_guard"

    def redact(self, text: str) -> str:
        s = str(text or "")
        for pat in _SECRET_PATTERNS:
            s = pat.sub("[hidden]", s)
        for env_k in (
            "GEMINI_API_KEY",
            "NVIDIA_API_KEY",
            "OPENROUTER_API_KEY",
            "ELEVENLABS_API_KEY",
            "BILOL_VOICE_SECRET",
            "OWNER_WEB_PIN",
            "UTAS_PASSWORD",
        ):
            val = os.getenv(env_k, "")
            if val and len(val) >= 4 and val in s:
                s = s.replace(val, "[hidden]")
        return s

    def sanitize_reply(self, text: str) -> str:
        cleaned = self.redact(text).strip()
        if not cleaned:
            return "Hozir javob olishda qisqa xatolik bo'ldi, aka."
        for bad, good in _KNOWN_CALQUE_FIXES.items():
            if bad in cleaned.lower():
                cleaned = re.sub(re.escape(bad), good, cleaned, flags=re.I)
        return cleaned
