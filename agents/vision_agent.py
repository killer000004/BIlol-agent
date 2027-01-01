"""VisionAgent: kamera (/vision) orqali bir martalik rasm tahlili."""

from .safety_guard import SafetyGuard, UZBEK_LANGUAGE_RULES


class VisionAgent:
    name = "vision_agent"

    def __init__(self, vision_fn=None, guard: SafetyGuard | None = None):
        self._vision_fn = vision_fn
        self._guard = guard or SafetyGuard()

    def handle(self, image_b64: str, question: str = "") -> str:
        q = self._guard.redact(question or "Bu rasmda nima bor? Qisqa va aniq o'zbek tilida tushuntiring.")
        prompt = f"{UZBEK_LANGUAGE_RULES}\n\n{q}"
        if callable(self._vision_fn):
            return self._vision_fn(image_b64, prompt)
        return "Kamera tahlil agenti hali ulanmagan, aka."
