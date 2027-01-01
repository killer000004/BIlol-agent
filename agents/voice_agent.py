"""VoiceAgent: tezkor ovozli/matnli muloqot va parallel AI poyga-routeri."""

import queue
import threading
from .info_agent import tashkent_now
from .safety_guard import SafetyGuard, UZBEK_LANGUAGE_RULES


class VoiceAgent:
    name = "voice_agent"

    def __init__(self, fast_ai_fn, guard: SafetyGuard):
        self._fast_ai_fn = fast_ai_fn
        self._guard = guard
        self._route_order = ["gemini", "nvidia", "openrouter"]
        self._lock = threading.Lock()

    def handle(self, text: str) -> str:
        now_uz = tashkent_now()
        prompt = (
            f"Siz Bilol ismli o'zbek tilidagi shaxsiy ovozli yordamchisiz. "
            f"Hozirgi O'zbekiston vaqti: {now_uz.strftime('%d.%m.%Y %H:%M')}. "
            f"{UZBEK_LANGUAGE_RULES} "
            f"Juda qisqa, tez va tabiiy gapirib javob bering (ko'pi bilan 1-2 jumla, kirish so'zlarsiz).\n\n"
            f"Savol: {self._guard.redact(text)}"
        )
        return self._fast_ai_fn(prompt)
