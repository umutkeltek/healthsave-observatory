"""Find a sentence that calls a higher heart rate, or a lower HRV, good news.

A small local model wrote "This increase in heart rate is an indication of
improved physical recovery", which is the wrong way round. The rule reads
English and Brazilian Portuguese and needs two things in one sentence:

* heart rate said to be up, or HRV said to be down (:func:`_changes`), and
* praise of recovery or fitness, or "a good sign" (:data:`_PRAISE`),

with the praise resting on that change: it is the change named last before the
praise, or the first one after it. A denial ("is not a sign of"), a contrast
("although your heart rate rose, ..."), and a suggestion after the fact ("so an
easier day may support better recovery") rest on something else and stay.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_I = re.IGNORECASE

# HRV and heart rate recovery come first: both contain the words "heart rate".
_METRIC = re.compile(
    r"(?P<hrv>heart[ -]?rate variability|\bhrv\b|\bsdnn\b|\brmssd\b|"
    r"variabilidade (?:d[ao]s? )?(?:sua |seus? )?"
    r"(?:frequência cardíaca|batimentos(?: cardíacos)?|fc\b)|"
    r"\bvfc\b)"
    r"|(?P<settling>heart[ -]?rate recovery|recuperação d[ao]s? (?:sua |seus? )?"
    r"(?:frequência cardíaca|batimentos(?: cardíacos)?))"
    r"|(?P<hr>heart[ -]?rates?\b|\bheart(?=\s+(?:\w+\s+){0,2}beat)|\bheartbeat|\bpulse\b|"
    r"\brhr\b|\bhr\b|"
    r"frequência cardíaca|ritmo cardíaco|coração(?=\s+(?:\w+\s+){0,2}bat)|\bbatimentos\b|"
    r"\bpulsação\b|(?<!temperatura do )(?<!temperatura de )\bpulso\b|\bfc\b|\bbpm\b)",
    _I,
)

_UP = (
    r"rose|ris(?:e|es|en|ing)|increas\w*|climb\w*|(?:went|gone|goes|going|is|was|are|were) up|up|"
    r"higher|high|upwards?|uptick|elevat\w*|raised|faster|quicker|jump\w*|grew|grown|above|"
    r"aument\w*|sub(?:iu|iram|ida|idas|indo|ido|ir|e|em)|elev(?:ou|aram|ada|ado|adas|ados|ação|ando)|"
    r"cresc\w*|(?:mais )?alt[ao]s?|mais acelerad[ao]s?|acelerad[ao]s?|acelerou|aceleração|"
    r"mais rápid[ao]s?|maior(?:es)?|acima"
)
_DOWN = (
    r"fell|fall(?:s|en|ing)?|drop\w*|decreas\w*|declin\w*|(?:went|gone|goes|going) down|down|"
    r"low|lower\w*|reduc\w*|dip(?:s|ped|ping)?|below|slow(?:er|ed|s|ing)?|sank|shrank|shrunk|"
    r"eas(?:ed|es|ing)|"
    r"diminu\w*|ca(?:iu|íram|indo|ído|ir|i|em)|qued[ao]s?|reduz\w*|redu[çc]\w*|"
    r"(?:mais )?baix[ao]s?|baixou|menor(?:es)?|abaixo|desc(?:eu|eram|ida|endo)|recu(?:ou|aram|o)|"
    r"mais lent[ao]s?|desaceler\w*"
)
_BACK = (
    r"recover\w*|settl\w*|return(?:ed|s|ing)|(?:came|went|bounced) back|came down|rebound\w*|"
    r"recuper\w*|voltou|voltaram|retorn\w+|normaliz\w+"
)
_DIRECTION = re.compile(rf"\b(?:(?P<back>{_BACK})|(?P<up>{_UP})|(?P<down>{_DOWN}))\b", _I)
_NOT = re.compile(
    r"(?:\b(?:not|never|no|nor|cannot|without|less|rather than|instead of|não|nem|nunca|sem|"
    r"jamais|menos|em vez de|ao invés de)|n[’']t)\b(?!\s+(?:only|just|só|apenas|somente)\b)",
    _I,
)
# "increase in your average resting" + heart rate: only these words may stand
# between a direction word and the metric it belongs to.
_LEADS_TO_METRIC = re.compile(
    r"^(?:\s+(?:in|of|to|on|for|trend|change|shift|tendência|your|the|a|an|this|that|average|resting|mean|overnight|night\w*|"
    r"daily|weekly|sleeping|walking|typical|usual|slight\w*|small|current|"
    r"d[eao]s?|n[ao]s?|em|para|por|sua|seus?|suas|média|médio|noturn[ao]|diári[ao]|repouso|"
    r"[+-]?\d+(?:[.,]\d+)?%?))*\s+$",
    _I,
)
# Where the words after a metric stop being about it.
_NEW_CLAUSE = re.compile(
    r";|\b(?:and|while|whereas|but|with|as|because|when|if|which|who|so|"
    r"e|mas|enquanto|com|porque|quando|se(?! recuper)|então|o que)\b",
    _I,
)

_GOOD = (
    r"better|improv\w*|good|great|strong(?:er)?|enhanced|solid|health(?:y|ier)|excellent|optimal|"
    r"faster|quicker|full(?:er)?|increas(?:ed|ing)|higher|positive|"
    r"melhor(?:es|a|ia|ou|ando|ad[ao])?|bo[am]|ótim[ao]|excelente|fort(?:e|alecid[ao])|saudável|"
    r"avanços?|progressos?|evolução|ganhos?|aprimorad[ao]|maior|positiv[ao]"
)
_BETWEEN = (
    r"(?:\s+(?:physical|overall|overnight|cardio(?:vascular)?|cardiac|aerobic|muscle|body|general|"
    r"heart|post-workout|autonomic|your|the|in|of|on|for|to|and|level|levels|state|progress|"
    r"físic[ao]|geral|cardíac[ao]|muscular|aeróbic[ao]|noturn[ao]|corpo|corporal|sua|seu|"
    r"d[eao]|n[ao]|em|para|a|o|e|nível))*\s+"
)
_ABOUT = (
    r"(?:recovery(?! scores?\b)|fitness|conditioning|shape|endurance|stamina|"
    r"(?:heart|cardiovascular) health|"
    r"recuperação|condicionamento|preparo|aptidão|resistência|forma(?= física|\b)|"
    r"condição física|capacidade (?:aeróbica|cardiorrespiratória)|"
    r"saúde (?:cardíaca|cardiovascular|do coração))"
)
_PRAISE = re.compile(
    rf"\b(?:{_GOOD}){_BETWEEN}{_ABOUT}\b"
    rf"|\b{_ABOUT}(?:\s+(?:física?|físico|geral|is|are|was|has|have|been|being|be|to|keeps|looks|seems|"
    rf"remains|appears|level|levels|also|também|está|estar|estão|foi|vem|fica|ficou|parece|continua|segue|sendo|mais|bem|"
    rf"not|não|isn[’']t|hasn[’']t))*\s+(?:{_GOOD}|on track|going well|gains?|progress\w*|"
    rf"em dia|indo bem|progred\w+|evolu\w+|avanç\w+|complet[ao])\b"
    r"|\brecover(?:ing|ed|s)?\s+(?:very\s+|quite\s+)?(?:well|better|nicely|fully|faster|more)\b"
    r"|\b(?:well|better|fully|more)[ -](?:recovered|rested|conditioned|trained)\b"
    r"|\b(?:fitter|adapting well|getting stronger)\b"
    r"|\brecuper(?:ando|ou|ad[ao])(?:-se)?\s+(?:muito\s+)?(?:bem|melhor|totalmente|plenamente)\b"
    r"|\b(?:bem|melhor|mais|totalmente)\s+(?:recuperad|condicionad|preparad|descansad)[ao]\b"
    r"|\b(?:mais\s+em|em\s+(?:boa|melhor|ótima))\s+forma\b"
    r"|\b(?:good|positive|healthy|encouraging|great|welcome|promising|reassuring)\s+"
    r"(?:signs?|signals?|indicat\w+|news|trend|change|development)\b"
    r"|\b(?:bo[am]s?|ótim[ao]s?|excelentes?)\s+(?:sina(?:l|is)|notícias?|indica\w+)\b"
    r"|\b(?:sina(?:l|is)|notícias?|indica\w+|mudanças?|tendências?)\s+"
    r"(?:muito\s+)?(?:positiv[ao]s?|bo[am]s?|saudáve(?:l|is)|encorajador(?:a|es)?|animador(?:a|es)?)\b",
    _I,
)
_CONTRAST = re.compile(
    r"\b(?:but|while|whereas|although|though|yet|however|despite|in spite of|"
    r"mas|enquanto|embora|porém|contudo|apesar|ainda que|mesmo (?:com|que))\b"
    r"(?!\s+(?:this|that|it|these|isso|isto|ess[ae]s?|est[ae]s?)\b)",
    _I,
)
_CONCEDED = re.compile(
    r"\b(?:although|though|despite|in spite of|even (?:with|though|if)|"
    r"embora|apesar|ainda que|mesmo (?:com|que))\b[^,;]*$",
    _I,
)
# "rose with exercise and dropped quickly after": the praise is for the way back.
_WAY_BACK = {
    "hr": re.compile(
        rf"\b(?:{_BACK}|fell|dropped|declined|eased|caiu|diminuiu|baixou|desceu)\b", _I
    ),
    "hrv": re.compile(rf"\b(?:{_BACK}|rose|climbed|increased|subiu|aumentou)\b", _I),
}
_HELPS = (
    r"(?:support|help|aid|allow|promot|encourag|boost|give|need|want|for\b|toward|prioriti|"
    r"ajud|favorec|apoi|contribu|permit|promov|para\b|precis|busc|prioriz)"
)
_SUGGESTION = re.compile(
    r"(?:[,;:\u2013\u2014]|\b(?:so|and|but|then|e|mas|então|portanto)\b)\s*"
    r"(?!(?:and\s+|e\s+)?(?:which|that|this|it|these|o que|que|isso|isto|ess[ae]s?|est[ae]s?)\b)"
    rf"[^,;]*\b{_HELPS}[^,;]*$",
    _I,
)
_HELPS_LEAD = re.compile(rf"\b{_HELPS}\w*\s+(?:\w+\s+){{0,3}}$", _I)
_SHARED = re.compile(
    r"\b(?:both|all|together|signs|signals|ambos|ambas|juntos|juntas|sinais)\b", _I
)
_POINTS_BACK = re.compile(
    r"^\W*(?:\w+,?\s+){0,2}(?P<many>these|those|ess[ae]s|est[ae]s|tais)?"
    r"(?(many)|(?:this|that|it|isso|isto|ess[ae]|est[ae]|tal))\b",
    _I,
)


@dataclass(frozen=True)
class _Change:
    start: int
    end: int
    metric: str  # "hr", "hrv" or "settling"
    wrong: bool  # heart rate up, or HRV down


def _direction(sentence: str, match: re.Match[str], stop: int) -> re.Match[str] | None:
    """The direction word that belongs to a metric."""
    before = None
    for word in _DIRECTION.finditer(sentence, 0, match.start()):
        if _LEADS_TO_METRIC.match(sentence[word.end() : match.start()]):
            before = word
    word = before
    if word is None:
        clause = _NEW_CLAUSE.search(sentence, match.end(), stop)
        word = _DIRECTION.search(sentence, match.end(), clause.start() if clause else stop)
    if word is None or _NOT.search(sentence, max(0, word.start() - 14), word.start()):
        return None
    return word


def _changes(sentence: str, praise: list[re.Match[str]]) -> list[_Change]:
    metrics = list(_METRIC.finditer(sentence))
    found = []
    for index, metric in enumerate(metrics):
        ends = [m.start() for m in metrics[index + 1 : index + 2]]
        ends += [p.start() for p in praise if p.start() >= metric.end()]
        kind = metric.lastgroup or ""
        if kind == "settling":
            found.append(_Change(metric.start(), metric.end(), kind, wrong=False))
            continue
        word = _direction(sentence, metric, min(ends, default=len(sentence)))
        if word is None:
            continue
        found.append(
            _Change(
                min(metric.start(), word.start()),
                max(metric.end(), word.end()),
                kind,
                wrong=word.lastgroup == ("up" if kind == "hr" else "down"),
            )
        )
    return found


def _rests_on(sentence: str, praise: re.Match[str], changes: list[_Change]) -> bool:
    if _NOT.search(praise.group(0)):
        return False
    before = [change for change in changes if change.end <= praise.start()]
    after = [change for change in changes if change.start >= praise.end()]
    if before:
        change = before[-1]
        between = sentence[change.end : praise.start()]
        shared = _SHARED.search(between) or _SHARED.search(sentence[: praise.end()])
        if not change.wrong and not (shared and any(c.wrong for c in before)):
            return False
        return not (
            _NOT.search(between)
            or _CONTRAST.search(between)
            or (change.wrong and _WAY_BACK[change.metric].search(between))
            or _CONCEDED.search(sentence[: change.start])
            or _SUGGESTION.search(between)
        )
    if after and after[0].wrong:
        between = sentence[praise.end() : after[0].start]
        lead = sentence[max(0, praise.start() - 24) : praise.start()]
        return not (
            _NOT.search(between)
            or _NOT.search(lead)
            or _HELPS_LEAD.search(lead)
            or _CONTRAST.search(between)
        )
    return False


class HeartDirection:
    """Read a brief sentence by sentence; remembers what "this" points back to."""

    def __init__(self) -> None:
        self._last: list[_Change] = []

    def wrong_way_round(self, sentence: str) -> bool:
        sentence = re.sub(r"[*_]+", "", sentence)
        praise = list(_PRAISE.finditer(sentence))
        changes = _changes(sentence, praise)
        points_back = _POINTS_BACK.match(sentence)
        if changes:
            self._last = changes
            return any(_rests_on(sentence, p, changes) for p in praise)
        if not points_back:
            if sentence.strip():
                self._last = []
            return False
        if not self._last:
            return False
        about = self._last if points_back.group("many") else self._last[-1:]
        return any(change.wrong for change in about) and any(
            not _NOT.search(sentence, 0, p.end()) for p in praise
        )
