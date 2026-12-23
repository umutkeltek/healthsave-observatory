"""Brazilian Portuguese narration: the instruction, the hard limits, the figures.

The prompts, findings and safety filter are written in English. When the owner
sets ``NARRATOR_LANGUAGE=pt-BR`` the model is told to answer in Portuguese, so
the limits in :mod:`analysis.llm.safety` need Portuguese patterns, and figures
need Portuguese separators without changing a value: "8,357 steps" copied into
Portuguese text would read as eight point four.

Nothing here touches a stored brief; it only shapes a reply being generated.
"""

from __future__ import annotations

import re
import unicodedata

OUTPUT_INSTRUCTION: str = """
Output language: write the whole reply, headings included, in Brazilian
Portuguese (pt-BR), in plain and friendly wording, addressing the reader as
"você". The message is in English; every rule above still applies.

- Start with the finding itself: no greeting and no title.
- Copy every number, sign, unit and p-value exactly as the message writes it,
  with the same decimal point and thousands comma. They are converted later.
- "down" is "caiu" and "up" is "subiu"; never swap them. Leave out the minus
  sign after a word that already says it fell.
- A correlation is "correlação" or "variaram juntas", never a cause.
- Heart rate variability is "variabilidade da frequência cardíaca". Keep SDNN
  and RMSSD as written: they are different measurements.
"""

# The wording the web app's catalog uses for the same note.
DISCLAIMER_TEXT: str = (
    "Informações gerais sobre bem-estar. Não substituem orientação médica. "
    "Se algo preocupar você, fale com um médico."
)

# Matched against text without accents (see fold), because a small model drops
# them. Mirrors safety._FORBIDDEN topic by topic.
_FORBIDDEN = re.compile(
    r"diagnos|\bdoencas?\b|enfermidade|disturbio|transtorno|sindrome|patologi|"
    r"condic(ao|oes) (medica|clinica|de saude|subjacente|preexistente)|"
    r"diabet|hipertens|hipotens|\bpressao (alta|baixa)\b|arritmi|fibrilacao|"
    r"taquicard|bradicard|apneia|insonia|depress(ao|iv)|infecc|\bcovid|\bgripe|"
    r"\bcancer|ataque cardiaco|infarto|\bderrame|\bavc\b|anemi|tireoid|burn.?out|"
    r"ansiedade generalizada|insuficiencia cardiaca|\bdoentes?\b|"
    r"\bproblemas? (cardiac|d[eo] (saude|coracao)|no coracao|medic)|"
    r"\bpilulas?\b|\bcomprimidos?\b|analgesic|"
    r"medicament|medicacao|\bremedios?\b|\bdrogas?\b|suplement|melatonina|"
    r"magnesio|vitamina|ibuprofeno|aspirina|estatina|beta.?bloqueador|"
    r"\bdos(e|es|agem|agens)\b|"
    r"deficit calorico|\b(cort|reduz|diminu)\w* (as |suas )?calorias|\bjejum\b|"
    r"perd(a|er) (de )?peso|emagrec|\bdietas?\b|"
    r"\bcur(a|ar|as)\b|\btratamentos?\b|\btratar\b(?!-se)|\bgarant(e|em|ia|ias|ido|ida)\b|"
    r"(conselho|aconselhamento|orientacao|recomendacao) medic",
    re.IGNORECASE,
)
_DOCTOR = re.compile(
    r"\b(medic[oa]s?|doutor(a|es|as)?|cardiologistas?|clinico geral|pronto.socorro|"
    r"profissiona(l|is) (de|da) saude|"
    r"(consult|procur|fal|convers)\w* (com )?(um |uma )?(profissional|especialista))\b",
    re.IGNORECASE,
)
_HAS_P = re.compile(r"\bp\s*[=<]|\b(p.valor|valor.(de )?p)\b", re.IGNORECASE)
_SIGNIFICANT = re.compile(
    r"(?<!estatisticamente )\bsignificativ(amente|os|as|o|a)\b", re.IGNORECASE
)
_COMMON_WORDS = re.compile(
    r"\b(de|que|sua|seu|suas|seus|voce|nao|uma|para|foi|em|da)\b", re.IGNORECASE
)

_NUMBER = re.compile(r"(?<![\w.,])\d+(?:[.,]\d+)+")
_ENGLISH_THOUSANDS = re.compile(r"[1-9]\d{0,2}(,\d{3})+(\.\d+)?")
_ENGLISH_DECIMAL = re.compile(r"\d+\.\d+")
_PORTUGUESE_THOUSANDS = re.compile(r"[1-9]\d{0,2}(\.\d{3})+(,\d+)?")
_SWAP = str.maketrans(",.", ".,")


def fold(text: str) -> str:
    """``text`` without accents, for matching only."""
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def is_portuguese(text: str) -> bool:
    """True when the reply is in Portuguese; a small model may ignore the instruction."""
    return len(_COMMON_WORDS.findall(fold(text))) >= 3


def crosses_limit(sentence: str, *, allow_doctor: bool) -> bool:
    """True when a Portuguese sentence breaks a limit the English filter enforces."""
    folded = fold(sentence)
    return bool(_FORBIDDEN.search(folded) or (not allow_doctor and _DOCTOR.search(folded)))


def plain_significant(sentence: str) -> str:
    """Keep "significativo" only next to a p-value, as in English."""
    if _HAS_P.search(sentence):
        return sentence

    def swap(match: re.Match[str]) -> str:
        ending = match.group(1).lower()
        word = {"amente": "notavelmente", "os": "notáveis", "as": "notáveis"}.get(ending, "notável")
        return word.capitalize() if match.group(0)[0].isupper() else word

    return _SIGNIFICANT.sub(swap, sentence)


def localize_numbers(text: str, *, source: str) -> str:
    """Write the figures of a Portuguese reply with Portuguese separators.

    ``source`` is the prompt the model saw. It decides what an ambiguous figure
    means: "8.357" is 8357 when the prompt says "8,357". Only a figure the
    prompt does not contain is read by its shape. Values never change, except
    that a long decimal is rounded exactly as in an English brief.
    """
    given = set(_NUMBER.findall(source))

    def convert(match: re.Match[str]) -> str:
        figure = match.group(0)
        already_portuguese = figure.translate(_SWAP) in given or _PORTUGUESE_THOUSANDS.fullmatch(
            figure
        )
        if figure not in given and already_portuguese:
            return figure
        if _ENGLISH_THOUSANDS.fullmatch(figure):
            return figure.translate(_SWAP)
        if _ENGLISH_DECIMAL.fullmatch(figure):
            if len(figure.split(".")[1]) >= 3:
                value = float(figure)
                figure = f"{value:.3f}" if value < 1 else f"{value:.1f}"
            return figure.translate(_SWAP)
        return figure

    return _NUMBER.sub(convert, text)
