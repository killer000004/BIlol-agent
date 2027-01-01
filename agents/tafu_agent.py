"""TafuAgent: faqat Admin PIN bilan talabalar bazasi, shartnoma, rasm va hisobotlar."""


class TafuAgent:
    name = "tafu_agent"

    PRIV_KEYWORDS = (
        "shartnoma", "kontrakt", "jshshr", "pinfl", "rasm", "rasim",
        "talaba", "baza", "qarzdor", "ijara", "xabar", "topshiriq", "guruh",
    )

    def __init__(self, query_fn=None):
        self._query_fn = query_fn

    def can_handle(self, text_low: str) -> bool:
        return any(k in text_low for k in self.PRIV_KEYWORDS)

    def handle(self, text: str, is_owner: bool = False) -> str:
        if not is_owner:
            return "Kechirasiz, bazadagi ma'lumotlarni faqat admin PIN bilan ko'rish mumkin."
        if callable(self._query_fn):
            return self._query_fn(text)
        return "Talabalar bazasi moduli hali ulanmagan, aka."
