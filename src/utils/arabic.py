import re
import unicodedata

_TATWEEL = "ـ"
_DIACRITICS = re.compile(r"[\u064B-\u065F\u0670]")
_ALEF_FORMS = str.maketrans({
    "أ": "ا",
    "إ": "ا",
    "آ": "ا",
    "ٱ": "ا",
    "ى": "ي",
})


def normalize_arabic_for_search(text: str) -> str:
    value = unicodedata.normalize("NFKC", text or "")
    value = value.replace(_TATWEEL, "")
    value = _DIACRITICS.sub("", value)
    value = value.translate(_ALEF_FORMS)
    value = re.sub(r"\s+", " ", value).strip()
    return value