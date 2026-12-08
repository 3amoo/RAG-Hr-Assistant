# ======================================================
# Import Libs
# ======================================================

import re


# ======================================================
# Func.
# ======================================================
# - tokenize — lower-case word tokens without punctuation
# - build_keyword_query — join meaningful terms for PostgreSQL websearch
# ======================================================

TOKEN_PATTERN = re.compile(r"[^\W_]+", re.UNICODE)
# Arabic diacritics and tatweel are not word characters for the tokenizer,
# so remove them before splitting to keep words intact.
_ARABIC_MARKS = re.compile(r"[\u0640\u064B-\u065F\u0670]")

STOPWORDS = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from",
    "has", "have", "how", "in", "is", "it", "of", "on", "or", "that",
    "the", "to", "was", "were", "what", "when", "where", "which", "who",
    "why", "with", "does", "do", "can", "i", "my", "we", "our", "you",
    "your", "this", "these", "those", "if", "after", "before", "not",
    "في", "من", "على", "إلى", "عن", "مع", "هو", "هي", "هذا", "هذه",
    "ذلك", "التي", "الذي", "ما", "هل", "و", "أو", "أن", "إن", "كان",
    "يكون", "بعد", "قبل", "عند", "كل", "أي", "كيف", "متى", "أين",
})


def tokenize(text: str) -> set[str]:
    return {
        token
        for token in TOKEN_PATTERN.findall(_ARABIC_MARKS.sub("", text.lower()))
        if len(token) > 1 and token not in STOPWORDS
    }


def build_keyword_query(text: str) -> str:
    return " OR ".join(sorted(tokenize(text)))
