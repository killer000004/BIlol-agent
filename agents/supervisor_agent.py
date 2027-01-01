"""SupervisorAgent: barcha ixtisoslashgan agentlarni boshqaruvchi Bosh Nazoratchi."""

import time
from .info_agent import InfoAgent
from .safety_guard import SafetyGuard
from .tafu_agent import TafuAgent
from .vision_agent import VisionAgent
from .voice_agent import VoiceAgent


class SupervisorAgent:
    name = "supervisor_agent"

    def __init__(self, fast_ai_fn, brief_fn=None, tafu_fn=None, vision_fn=None):
        self.guard = SafetyGuard()
        self.info = InfoAgent(brief_fn=brief_fn)
        self.tafu = TafuAgent(query_fn=tafu_fn)
        self.voice = VoiceAgent(fast_ai_fn=fast_ai_fn, guard=self.guard)
        self.vision = VisionAgent(vision_fn=vision_fn, guard=self.guard)

    def roster(self) -> list[dict]:
        return [
            {"name": self.name, "role": "Bosh nazoratchi (yo'naltirish va sifat nazorati)"},
            {"name": self.voice.name, "role": "Tezkor ovozli suhbat va o'zbek tili"},
            {"name": self.info.name, "role": "Soat, sana, ob-havo va yangiliklar"},
            {"name": self.tafu.name, "role": "Talabalar bazasi va hujjatlar (Admin PIN)"},
            {"name": self.vision.name, "role": "Kamera va rasm tahlili"},
            {"name": self.guard.name, "role": "Xavfsizlik (kalit/parol yashirish) va til filtri"},
        ]

    def route(self, text: str, is_owner: bool = False) -> tuple[str, dict]:
        t0 = time.time()
        safe_text = self.guard.redact(text).strip()
        low = safe_text.lower()

        if self.info.can_handle(low):
            agent_name = self.info.name
            raw_reply = self.info.handle(safe_text)
        elif self.tafu.can_handle(low):
            agent_name = self.tafu.name
            raw_reply = self.tafu.handle(safe_text, is_owner=is_owner)
        else:
            agent_name = self.voice.name
            raw_reply = self.voice.handle(safe_text)

        final_reply = self.guard.sanitize_reply(raw_reply)
        latency_ms = int((time.time() - t0) * 1000)
        return final_reply, {
            "supervisor": self.name,
            "agent": agent_name,
            "latency_ms": latency_ms,
        }
