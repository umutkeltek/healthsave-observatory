"""Find a sentence that calls a higher heart rate, or a lower HRV, good news.

A small local model wrote "This increase in heart rate is an indication of
improved physical recovery", which is the wrong way round. The rule reads
English and Brazilian Portuguese and needs two things in one sentence:

* heart rate said to be up, or HRV said to be down (:func:`_changes`), and
* praise of recovery or fitness, or "a good sign" (:data:`_PRAISE`), or any
  good word that a phrase such as "which shows" ties to it (:data:`_MEANS_GOOD`),

with the praise resting on that change: it is the change named last before the
praise, or the first one after it. A denial ("is not a sign of"), a contrast
("although your heart rate rose, ..."), and a suggestion after the fact ("so an
easier day may support better recovery") rest on something else and stay.

"Good news!" as a sentence of its own goes when the sentence beside it is such
a change; the change itself is a fact and stays.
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
    r"aument\w*|sub(?:iu|iram|ida|idas|indo|ido|ir|e|em)|elev(?:ou|aram|ada|ado|adas|ados|ação|"
    r"ando)|"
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
# "went from 54 to 61": the numbers say which way. "Ranged from" says nothing.
_FROM_TO = re.compile(
    r"\b(?:went|gone|going|moved|moving|changed|changing|shifted|"
    r"passou|passaram|passando|foi|foram|mudou|mudaram|saiu)\s+(?:from|de)\s+"
    r"(\d+(?:[.,]\d+)?)(?:\s*(?:bpm|ms))?\s+(?:to|para|a)\s+(\d+(?:[.,]\d+)?)",
    _I,
)
# Portuguese "no" is "in the": the English word counts only before what it denies.
_NOT = re.compile(
    r"(?:\b(?:not|never|nor|no(?=\s+(?:longer|signs?|indication|evidence|proof|guarantee|reason|"
    r"clear|real|good|better|change|improvement|link|direct|cause|more|such|great)\b)|"
    r"cannot|without|less|rather than|instead of|não|nem|nunca|sem|"
    r"jamais|menos|em vez de|ao invés de)|n[’']t)\b(?!\s+(?:only|just|só|apenas|somente)\b)",
    _I,
)
# "increase in your average resting" + heart rate: only these words may stand
# between a direction word and the metric it belongs to.
_LEADS_TO_METRIC = re.compile(
    r"^(?:\s+(?:in|of|to|on|for|trend|change|shift|tendência|your|the|a|an|this|that|average|"
    r"resting|mean|overnight|night\w*|"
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
    rf"|\b{_ABOUT}(?:\s+(?:física?|físico|geral|is|are|was|has|have|been|being|be|to|keeps|looks|"
    rf"seems|"
    rf"remains|appears|level|levels|also|também|está|estar|estão|foi|vem|fica|ficou|parece|"
    rf"continua|segue|sendo|mais|bem|"
    rf"not|não|isn[’']t|hasn[’']t))*\s+(?:{_GOOD}|on track|going well|gains?|progress\w*|"
    rf"em dia|indo bem|progred\w+|evolu\w+|avanç\w+|complet[ao])\b"
    r"|\brecover(?:ing|ed|s)?\s+(?:very\s+|quite\s+)?(?:well|better|nicely|fully|faster|more|"
    r"properly)\b"
    r"|\b(?:well|better|fully|more)[ -](?:recovered|rested|conditioned|trained)\b"
    r"|\b(?:more|mais) (?:endurance|stamina|fitness|resistência|condicionamento|preparo)\b"
    r"(?!\s+(?:work|training|sessions?)\b)"
    r"|\b(?:fitter|adapting well|getting stronger|respond(?:s|ed|ing)\s+(?:very\s+)?(?:well|"
    r"nicely)|"
    r"(?:paying|paid) off|respond(?:e|eu|endo)\s+(?:muito\s+)?bem|"
    r"d(?:á|eu|ando)\s+(?:certo|resultados?|frutos))\b"
    r"|\b(?:pleased|glad|happy|good|great|nice) to see\b"
    r"|\b(?:something to be|be) proud of\b|\bmotivo de orgulho\b|\brecovering just fine\b"
    r"|\b(?:training|plan|treino|plano)(?: de treino)? (?:is working|(?:está|estão) funcionando)\b"
    r"|\b(?:more|mais) (?:efficient|eficientes?)\b"
    r"|\b(?:feliz(?:es)?|contentes?|bom|ótimo)\s+(?:em\s+|por\s+|de\s+)?ver\b"
    r"|\bwhat (?:we|you)(?:\s+\w+)?\s+(?:like|love|want|hope)d?\s+to\s+see\b"
    r"|\bque (?:(?:queremos|queríamos|esperamos|esperávamos|você quer)|gostamos de) ver\b"
    r"|\brecuper(?:ando|ou|ad[ao])(?:-se)?\s+(?:muito\s+)?"
    r"(?:bem|melhor|totalmente|plenamente|direito|corretamente|mais (?:rápido|rapidamente|"
    r"depressa))\b"
    r"|\b(?:bem|melhor|mais|totalmente)\s+(?:recuperad|condicionad|preparad|descansad)[ao]\b"
    r"|\b(?:mais\s+em|em\s+(?:boa|melhor|ótima))\s+forma\b"
    r"|\b(?:good|positive|healthy|encouraging|great|welcome|promising|reassuring)\s+"
    r"(?:signs?|signals?|indicat\w+|news|trend|change|development|results?)\b"
    r"|\b(?:bo[am]s?|ótim[ao]s?|excelentes?)\s+"
    r"(?:sina(?:l|is)|notícias?|indica\w+|resultados?|evolução|tendências?)\b"
    r"|\b(?:sina(?:l|is)|notícias?|indica\w+|mudanças?|tendências?|evolução|resultados?|"
    r"avanços?)\s+"
    r"(?:muito\s+)?(?:positiv[ao]s?|bo[am]s?|saudáve(?:l|is)|encorajador(?:a|es)?|promissor(?:a|"
    r"es|as)?|animador(?:a|"
    r"es)?)\b",
    _I,
)
_CONTRAST = re.compile(
    r"\b(?:(?<!nothing )but|while|whereas|although|though|yet|however|despite|in spite of|"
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
_HELPS_VERB = (
    r"support|help|aid|allow|promot|encourag|boost|give|need|toward|prioriti|"
    r"ajud|favorec|apoi|contribu|permit|promov|precis|busc|prioriz"
)
_HELPS = rf"(?:{_HELPS_VERB}|want|for\b|para\b)"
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
# The words that say what a change means, right after it: "..., which shows ..."
_MEANS = (
    r"(?:which|suggest\w*|show(?:s|ing|ed)?|indicat\w*|mean(?:s|ing)|reflect\w*|point(?:s|ing) to|"
    r"signal(?:s|l?ing)?|prov(?:es|ing)|(?:is|was|are)|(?<=, )an?|thanks to|bodes|"
    r"(?:and )?(?:this|that)|o que|(?:e )?isso|suger\w+|mostra\w*|indica\w*|signific\w+|"
    r"reflet\w+|reflexo|aponta\w*|"
    r"evidence|proof|prova|sinal|resultado|(?:é|foi|são)|(?<=, )uma?)"
)
_GOOD_WORD = (
    r"(?:(?<!as )well(?!-)(?!\s+(?:above|below|over|under|outside|beyond))|positive(?:ly)?|"
    r"(?:good|great)(?!\s+(?:reason|reminder|moment|time|idea|cue|question|deal|night))|"
    r"excellent|fantastic|win|healthy|healthier|balanced|optimal|better|improv(?:ed|ing|ement)|"
    r"what (?:you|we) want|"
    r"(?:strong|stronger)(?!\s+(?:effort|workout|training|session|exercise|exertion))|"
    r"(?<!tão )bem(?!\s+(?:acima|abaixo|mais|menos))|positiv[ao]s?|"
    r"(?:bo[am]|ótim[ao])(?!\s+(?:motivo|razão|lembrete|momento|hora|ideia|pergunta|parte|noite))|"
    r"excelente|vitória|conquista|saudáve(?:l|is)|equilibrad[ao]|melhor(?:ou|ando|a|ia)?|"
    r"o que (?:se|você) quer|"
    r"(?<!esforço )(?<!treino )(?<!exercício )(?<!ritmo )fort(?:e|alecid[ao])(?!\s+(?:esforço|"
    r"treino)))"
)
_MEANS_GOOD = re.compile(
    rf"^[^,;:]{{0,40}}[,;:\s\u2013\u2014-]*\b{_MEANS}\b(?:[^\w.;]+\w+){{0,9}}?[^\w.;]+{_GOOD_WORD}\b",
    _I,
)
_MEANS_FITNESS = re.compile(
    rf"^[^,;:]{{0,40}}[,;:\s\u2013\u2014-]*\b{_MEANS}\b(?:[^\w.;]+\w+){{0,9}}?[^\w.;]+"
    rf"(?:{_ABOUT}|gains|ganhos|adapting|adaptation|adaptando|adaptação)\b",
    _I,
)
# Words that keep such a claim open, or turn it round: "recovery is still under way".
_OPEN = re.compile(
    r"\b(?:still|incomplete|slow\w*|less|lower\w*|reduc\w*|poor\w*|worse|affect\w*|influenc\w*|"
    r"interfer\w*|depend\w*|delay\w*|part of (?:your |the )?recovery|more time|common|"
    r"normal|often|score|"
    r"ainda|incomplet\w+|lent\w+|men(?:os|or)|pior|afet\w+|reduz\w*|mais tempo|comum|demor\w+|"
    r"parte da (?:sua )?recuperação|pontuação)\b",
    _I,
)
_CHEER = re.compile(
    r"^\W*(?:(?:that(?:[’']s| is)|this is|isso é|é)\s+)?(?:(?:some|a|an|uma?|really|very|"
    r"muito)\s+)*"
    r"(?:(?:good|great|excellent|fantastic|nice|wonderful|amazing)\s+(?:news|work|job|progress|"
    r"going)|"
    r"well done|congrat\w+|keep it up|keep up the good work|"
    r"parabéns|continue assim|mandou bem|bem|"
    r"(?:bom|ótimo|excelente|belo)\s+(?:trabalho|progresso|resultado)|"
    r"(?:boa|ótima|excelente)s?\s+(?:notícia|evolução)s?)"
    r"(?:\s+(?:for|on|to|para|pel[ao]|a)\s+[\w ]{1,30})?\W*$",
    _I,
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


def _number(text: str) -> float:
    return float(text.replace(",", "."))


def _direction(sentence: str, match: re.Match[str], stop: int) -> tuple[int, int, str] | None:
    """Where the words that say which way a metric went stand, and which way that is."""
    before = None
    for word in _DIRECTION.finditer(sentence, 0, match.start()):
        if _LEADS_TO_METRIC.match(sentence[word.end() : match.start()]):
            before = word
    word = before
    if word is None:
        clause = _NEW_CLAUSE.search(sentence, match.end(), stop)
        end = clause.start() if clause else stop
        word = _DIRECTION.search(sentence, match.end(), end)
        numbers = _FROM_TO.search(sentence, match.end(), end)
        if numbers and (word is None or numbers.start() < word.start()):
            first, last = _number(numbers.group(1)), _number(numbers.group(2))
            way = "up" if last > first else "down" if last < first else ""
            return (numbers.start(), numbers.end(), way) if way else None
    if word is None or _NOT.search(sentence, max(0, word.start() - 14), word.start()):
        return None
    return word.start(), word.end(), word.lastgroup or ""


def _changes(sentence: str, praise: list[re.Match[str]]) -> list[_Change]:
    metrics: list[re.Match[str]] = []
    for metric in _METRIC.finditer(sentence):
        # "Heart rate rose from 55 bpm": the unit is not a second metric.
        if metric.group(0).lower() != "bpm" or not metrics or metrics[-1].lastgroup != "hr":
            metrics.append(metric)
    found = []
    for index, metric in enumerate(metrics):
        ends = [m.start() for m in metrics[index + 1 : index + 2]]
        ends += [p.start() for p in praise if p.start() >= metric.end()]
        kind = metric.lastgroup or ""
        if kind == "settling":
            found.append(_Change(metric.start(), metric.end(), kind, wrong=False))
            continue
        direction = _direction(sentence, metric, min(ends, default=len(sentence)))
        if direction is None:
            continue
        start, end, way = direction
        found.append(
            _Change(
                min(metric.start(), start),
                max(metric.end(), end),
                kind,
                wrong=way == ("up" if kind == "hr" else "down"),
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


def _means_good(sentence: str, change: _Change, stop: int) -> bool:
    """Whether the words after a change for the worse call it good."""
    after = sentence[change.end : stop]
    if _CONCEDED.search(sentence[: change.start]) or re.search(rf"\b(?:{_HELPS_VERB})", after, _I):
        return False
    good, fitness = _MEANS_GOOD.match(after), _MEANS_FITNESS.match(after)
    if fitness and _OPEN.search(after):
        fitness = None
    return any(
        not (
            _NOT.search(claim.group(0))
            or _CONTRAST.search(claim.group(0))
            or _WAY_BACK[change.metric].search(re.sub(_ABOUT, "", claim.group(0)))
        )
        for claim in (good, fitness)
        if claim
    )


def _cheered_at(sentence: str) -> bool:
    """Whether "Good news!" before this sentence would cheer a change for the worse."""
    changes = _changes(sentence, list(_PRAISE.finditer(sentence)))
    if not changes or not changes[0].wrong:
        return False
    first = changes[0]
    return not (
        _CONCEDED.search(sentence[: first.start])
        or _WAY_BACK[first.metric].search(sentence, first.end)
        or _CONTRAST.search(sentence, first.end)
    )


class HeartDirection:
    """Read a brief sentence by sentence; remembers what "this" points back to."""

    def __init__(self) -> None:
        self._last: list[_Change] = []

    def wrong_way_round(self, sentence: str, following: str = "") -> bool:
        sentence = re.sub(r"[*_]+", "", sentence)
        if _CHEER.match(sentence):
            before = bool(self._last) and self._last[-1].wrong
            return before or _cheered_at(re.sub(r"[*_]+", "", following))
        praise = list(_PRAISE.finditer(sentence))
        changes = _changes(sentence, praise)
        points_back = _POINTS_BACK.match(sentence)
        if changes:
            self._last = changes
            stops = [change.start for change in changes[1:]] + [len(sentence)]
            return any(_rests_on(sentence, p, changes) for p in praise) or any(
                change.wrong and _means_good(sentence, change, stop)
                for change, stop in zip(changes, stops, strict=True)
            )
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
