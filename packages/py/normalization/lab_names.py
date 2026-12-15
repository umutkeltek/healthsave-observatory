"""Second reading pass for pt-BR, es, de and fr result lines that the main reader skipped."""

from __future__ import annotations

import re
import unicodedata

from contracts.lab_imports import LabDocumentPage, LabReviewRow

from .labs import MARKER_CATALOG, normalize_unit, unit_dimension

NO_ROWS_MESSAGE = (
    "No test names were recognised. This reader knows common test names in English, "
    "Portuguese, Spanish, German and French, and printed LOINC codes; add results with "
    "Add a result."
)
NAMES_REFUSED_MESSAGE = (
    "Test names were found, but their values or units could not be read safely. "
    "Add them with Add a result."
)


def _fold(text: str) -> tuple[str, list[int]]:
    folded, origin = [], []
    for index, char in enumerate(text):
        base = "".join(
            c for c in unicodedata.normalize("NFKD", char) if not unicodedata.combining(c)
        ).casefold()
        folded.append(base)
        origin.extend([index] * len(base))
    origin.append(len(text))
    return "".join(folded), origin


# Reviewed names for catalog markers only, as printed on pt-BR, es, de and fr
# reports. A localized match must also carry a unit that fits the marker.
_LOCALIZED_NAMES = {
    "718-7": (
        "hemoglobina",
        "hämoglobin",
        "hb",
        "hémoglobine",
    ),
    "4544-3": ("hematócrito", "hematocrito", "hämatokrit", "hkt", "hématocrite"),
    "789-8": (
        "hemácias",
        "eritrócitos",
        "hematíes",
        "eritrocitos",
        "glóbulos rojos",
        "erythrozyten",
        "hématies",
        "érythrocytes",
        "globules rouges",
    ),
    "6690-2": (
        "leucócitos",
        "leucocitos",
        "glóbulos blancos",
        "leukozyten",
        "leucocytes",
        "globules blancs",
    ),
    "777-3": ("plaquetas", "thrombozyten", "plaquettes"),
    "2276-4": ("ferritina", "ferritine"),
    "2498-4": ("ferro sérico", "ferro", "hierro sérico", "hierro", "eisen", "fer sérique", "fer"),
    "2132-9": ("vitamina b12", "vitamine b12"),
    "1989-3": (
        "25-oh vitamina d3",
        "25-hidroxivitamina d3",
        "25-oh-vitamin d3",
        "25-hydroxy-vitamin d3",
        "25-oh vitamine d3",
        "25-hydroxyvitamine d3",
    ),
    "4548-4": (
        "hemoglobina glicada",
        "hemoglobina glicosilada",
        "hemoglobina glucosilada",
        "glykiertes hämoglobin",
        "glykohämoglobin",
        "hémoglobine glyquée",
        "hémoglobine glycosylée",
    ),
    "2345-7": ("glicose", "glicemia", "glucosa", "glucemia", "glukose", "glycémie"),
    "2093-3": ("colesterol total", "gesamtcholesterin", "cholesterin gesamt", "cholestérol total"),
    "2085-9": (
        "colesterol hdl",
        "hdl colesterol",
        "hdl-colesterol",
        "colesterol-hdl",
        "hdl-cholesterin",
        "hdl cholesterin",
        "cholestérol hdl",
        "hdl cholestérol",
        "hdl-cholestérol",
    ),
    "2571-8": ("triglicerídeos", "triglicérides", "triglicéridos", "triglyceride", "triglyzeride"),
    "3016-3": ("tsh ultrassensível", "tsh ultrasensible"),
    "3024-7": ("t4 livre", "t4 libre", "freies t4", "ft4"),
    "3084-1": ("ácido úrico",),
    "2157-6": ("creatinoquinase total", "creatina quinase total", "ck total"),
    "2160-0": ("creatinina", "kreatinin", "créatinine"),
    "1988-5": (
        "proteína c reativa",
        "proteína c reactiva",
        "c-reaktives protein",
        "protéine c réactive",
        "pcr",
    ),
    "1742-6": (
        "tgp",
        "alanina aminotransferase",
        "alanina aminotransferasa",
        "gpt",
        "alat",
        "alanine aminotransférase",
    ),
    "1920-8": (
        "tgo",
        "aspartato aminotransferase",
        "aspartato aminotransferasa",
        "got",
        "asat",
        "aspartate aminotransférase",
    ),
}
_LDL_NAMES = (
    "colesterol ldl",
    "ldl colesterol",
    "ldl-colesterol",
    "colesterol-ldl",
    "ldl-cholesterin",
    "ldl cholesterin",
    "cholestérol ldl",
    "ldl cholestérol",
    "ldl-cholestérol",
)
_LDL_CALCULATED = ("calculado", "calculada", "berechnet", "calculé", "calculée", "friedewald")
_LOCALIZED_NAMES["13457-7"] = tuple(
    f"{name} {word}" for name in _LDL_NAMES for word in _LDL_CALCULATED
)
_ALIASES = {_fold(name)[0]: loinc for loinc, names in _LOCALIZED_NAMES.items() for name in names}
_NAMES_ONLY = {_fold(name)[0] for name in _LDL_NAMES}
_LABEL = re.compile(
    r"^(?:[•·*–-]\s*|\d{1,2}[.)]\s+)?("
    + "|".join(
        re.escape(alias) for alias in sorted({*_ALIASES, *_NAMES_ONLY}, key=len, reverse=True)
    )
    + r")(?=[\s:.(\[]|$)"
)
_NUMBER = r"\d+(?:,\d+)?"
_SHAPE = re.compile(
    rf"(?:\s*\.{{2,}}\s*:?\s*|\s*:\s*|\s+)(?P<value>{_NUMBER})\s+(?P<unit>\S+)"
    rf"(?:\s+(?P<low>{_NUMBER})(?:\s*[-–]\s*|\s+(?:a|até|bis|à)\s+)(?P<high>{_NUMBER})"
    r"(?:\s+(?P<range_unit>\S+))?)?",
    re.IGNORECASE,
)
_RANGE_WORDS = {"-", "–", "a", "até", "bis", "à"}
_UNIT_FAMILIES = {"2345-7": ("2345-7", "14749-6"), "4548-4": ("4548-4", "59261-8")}
_BRACKETS = re.compile(r"[()\[\]{}<>]")
_ABBREVIATIONS = {
    "4548-4": {"hba1c", "a1c"},
    "1742-6": {"alt", "tgp", "gpt"},
    "1920-8": {"ast", "tgo", "got"},
    "718-7": {"hgb", "hb"},
    "2157-6": {"ck"},
}


def _unit_code(loinc: str, unit: str) -> str | None:
    if unit.casefold() in _RANGE_WORDS:
        return None
    ucum = normalize_unit(unit)
    if ucum is None:
        return None
    fitting = [
        code
        for code in _UNIT_FAMILIES.get(loinc, (loinc,))
        if unit_dimension(MARKER_CATALOG[code].canonical_unit) == unit_dimension(ucum)
    ]
    return fitting[0] if len(fitting) == 1 else None


def _number(text: str) -> float:
    return float(text.replace(",", "."))


def read_line(line: str) -> dict | str | None:
    """A row, "refused" when a known name heads a line that does not fit, or None."""
    try:
        folded, origin = _fold(line)
        label = _LABEL.match(folded)
        if not label:
            return None
        if label[1] not in _ALIASES:
            return "refused"
        rest = line[origin[label.end(1)] :]
        aside = re.match(r"\s+\(([^()]*)\)", rest)
        if aside and aside[1].strip().casefold() in _ABBREVIATIONS.get(_ALIASES[label[1]], ()):
            rest = rest[aside.end() :]
        shape = _SHAPE.fullmatch(rest)
        if not shape or _BRACKETS.search(rest) or re.search(r"\b\d{1,7}-\d\b", line):
            return "refused"
        loinc = _unit_code(_ALIASES[label[1]], shape["unit"])
        if loinc is None:
            return "refused"
        if shape["low"] is not None and not _number(shape["low"]) < _number(shape["high"]):
            return "refused"
        if shape["range_unit"] is not None and normalize_unit(
            shape["range_unit"]
        ) != normalize_unit(shape["unit"]):
            return "refused"
        return {
            "loinc": loinc,
            "value": shape["value"],
            "unit": shape["unit"],
            "low": shape["low"] or "",
            "high": shape["high"] or "",
        }
    except Exception:
        return "refused"


def _main_names(line: str, main_aliases: dict[str, str]) -> bool:
    if any(code in MARKER_CATALOG for code in re.findall(r"\b(\d{1,7}-\d)\b", line)):
        return True
    return any(
        re.match(re.escape(alias) + r"(?=\s|:|$)", line, re.IGNORECASE) for alias in main_aliases
    )


def add_localized_rows(
    pages: list[LabDocumentPage],
    rows: list[LabReviewRow],
    evidence: dict[str, dict],
    conflicts: list[str],
    main_aliases: dict[str, str],
    limit: int,
    skip: frozenset[str] | set[str] = frozenset(),
) -> bool:
    """Add rows for lines the main reader skipped. Return True when any test name was seen."""
    names_found = bool(conflicts)
    added = False
    for page in pages:
        for number, raw in enumerate(page.text.splitlines(), 1):
            row_id = f"p{page.page}-l{number}"
            seen = row_id in evidence or row_id in skip
            if seen or f"Page {page.page}, line {number}" in conflicts:
                names_found = True
                continue
            line = " ".join(raw.split())
            names_found = names_found or _main_names(line, main_aliases)
            found = read_line(line)
            if found is None:
                continue
            names_found = True
            if found == "refused":
                continue
            try:
                row = LabReviewRow(
                    row_id=row_id,
                    loinc=found["loinc"],
                    marker_name=MARKER_CATALOG[found["loinc"]].name,
                    value=found["value"],
                    unit=found["unit"],
                    reference_low=found["low"],
                    reference_high=found["high"],
                )
            except Exception:
                continue
            if len(rows) >= limit:
                continue
            rows.append(row)
            evidence[row_id] = {"source_page": page.page, "source_excerpt": line[:2000]}
            added = True
    if added:
        rows.sort(key=lambda row: tuple(int(n) for n in re.findall(r"\d+", row.row_id)))
    return names_found
