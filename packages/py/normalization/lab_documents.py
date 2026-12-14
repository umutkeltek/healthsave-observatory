"""Local document extraction. Every proposed field remains subject to review."""

from __future__ import annotations

import csv
import io
import os
import re
import selectors
import shutil
import subprocess
import tempfile
import time
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from contracts._base import DEFAULT_OWNER_ID
from contracts.lab_imports import LabDocumentPage, LabReviewRow

from .labs import (
    MARKER_CATALOG,
    LabCsvParse,
    normalize_unit,
    parse_lab_csv,
    unit_dimension,
)

MAX_DOCUMENT_BYTES = 5 * 1024 * 1024
MAX_PAGES = 12
MAX_TEXT = 150_000
MAX_ROWS = 250
FIELDS = (
    "specimen_datetime",
    "loinc",
    "marker_name",
    "value",
    "unit",
    "reference_low",
    "reference_high",
    "lab",
    "panel",
)
_NUMBER = r"(?:<=|>=|[<>≤≥])?[+-]?\d+(?:[.,]\d+)?"
NO_ROWS_MESSAGE = (
    "No test names were recognised. This reader knows common test names in English, "
    "Portuguese, Spanish, German and French, and printed LOINC codes; add results with "
    "Add a result."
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


_ENGLISH_ALIASES = {_fold(m.name)[0]: m.loinc for m in MARKER_CATALOG.values()}
_ENGLISH_ALIASES.update(
    {
        "haemoglobin": "718-7",
        "hemoglobin": "718-7",
        "hgb": "718-7",
        "hba1c": "4548-4",
        "25-oh vitamin d": "1989-3",
        "ldl cholesterol": "13457-7",
    }
)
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
    "13457-7": (
        "colesterol ldl",
        "ldl colesterol",
        "ldl-colesterol",
        "colesterol-ldl",
        "ldl-cholesterin",
        "ldl cholesterin",
        "cholestérol ldl",
        "ldl cholestérol",
        "ldl-cholestérol",
    ),
    "2571-8": ("triglicerídeos", "triglicérides", "triglicéridos", "triglyceride", "triglyzeride"),
    "3016-3": ("tsh ultrassensível", "tsh ultrasensible"),
    "3024-7": ("t4 livre", "t4 libre", "freies t4", "ft4"),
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
_LOCALIZED_ALIASES = {
    _fold(name)[0]: loinc for loinc, names in _LOCALIZED_NAMES.items() for name in names
}
_ALIASES = {**_LOCALIZED_ALIASES, **_ENGLISH_ALIASES}
_ENGLISH_ORDER = sorted(_ENGLISH_ALIASES, key=len, reverse=True)
_LABEL = re.compile(
    r"^(?:[•·*–-]\s*|\d{1,2}[.)]\s+)?("
    + "|".join(re.escape(a) for a in sorted(_ALIASES, key=len, reverse=True))
    + r")(?=[\s:(\[]|$)"
)
_SAME_TEST = {
    "13457-7": {
        "calculado",
        "calculada",
        "calculated",
        "calculee",
        "calcule",
        "berechnet",
        "friedewald",
    },
}
_NEEDS_QUALIFIER = {"13457-7"}
_UNIT_FAMILIES = {"2345-7": ("2345-7", "14749-6"), "4548-4": ("4548-4", "59261-8")}
_ENGLISH_GROUPED = re.compile(r"^[1-9]\d{0,2}(?:,\d{3})+$")
_RANGE_WORDS = {"-", "–", "a", "até", "ate", "bis", "à", "to"}
_STRICT = {
    english: re.compile(
        rf"(?P<value>(?:<=|>=|[<>≤≥])?[+-]?{number})\s+{flag}(?P<unit>\S+)"
        rf"(?:\s+(?P<low>{number})\s*(?:[-–]|\s{words}\s)\s*(?P<high>{number})"
        r"(?:\s+(?P<range_unit>\S+))?)?\s*",
        re.IGNORECASE,
    )
    for english, number, flag, words in (
        (True, r"\d+(?:[.,]\d+)?", r"(?:(?:H|L|HIGH|LOW|\*{1,2})\s+)?", "(?!)"),
        (False, r"\d+(?:,\d+)?", "", "(?:a|até|bis|à)"),
    )
}
_FALLBACK_WORDS = re.compile(
    r"(?<![^\W\d_])(?:"
    + "|".join(
        re.escape(a)
        for a in sorted(set(_LOCALIZED_ALIASES) - set(_ENGLISH_ALIASES), key=len, reverse=True)
    )
    + r")(?![^\W\d_])"
)
NAMES_REFUSED_MESSAGE = (
    "Test names were found, but their values or units could not be read safely. "
    "Add them with Add a result."
)
# A generic analyte label can accompany either explicitly printed measurement
# code. This does not convert between their units or choose a missing code.
_RELATED_CODES = ({"2345-7", "14749-6"}, {"4548-4", "59261-8"})


@dataclass(frozen=True)
class ExtractedDocument:
    pages: list[LabDocumentPage]
    rows: list[LabReviewRow]
    warnings: list[str]
    evidence: dict[str, dict]


def _unit_code(loinc: str, unit: str) -> str | None:
    ucum = normalize_unit(unit)
    if ucum is None or unit.casefold() in _RANGE_WORDS:
        return None
    fitting = [
        code
        for code in _UNIT_FAMILIES.get(loinc, (loinc,))
        if unit_dimension(MARKER_CATALOG[code].canonical_unit) == unit_dimension(ucum)
    ]
    return fitting[0] if len(fitting) == 1 else None


def _grouped(text: str | None) -> bool:
    return bool(text) and bool(_ENGLISH_GROUPED.match(text.lstrip("<>=≤≥+-")))


def _number(text: str, english: bool) -> float:
    return float(text if english else text.replace(",", "."))


@dataclass(frozen=True)
class _Label:
    loinc: str
    tail: str
    english: bool


def _english_label(line: str) -> str | None:
    for alias in _ENGLISH_ORDER:
        if re.match(re.escape(alias) + r"(?=\s|:|$)", line, re.IGNORECASE):
            return alias
    return None


def _same_test_bracket(loinc: str, tail: str) -> tuple[str, re.Match | None]:
    aside = re.match(r"\s*\(([^()]{1,40})\)", tail)
    if not aside:
        return "none", None
    meaning = _fold(" ".join(aside[1].split()))[0]
    named = _ALIASES.get(meaning)
    if named and named != loinc:
        return "conflict", aside
    if named or meaning in _SAME_TEST.get(loinc, ()):
        return "same", aside
    return "other", aside


def _localized_label(line: str, english: str | None) -> _Label | str | None:
    folded, origin = _fold(line)
    found = _LABEL.match(folded)
    if not found:
        return None
    label = found[1]
    printed_label = line[origin[found.start(1)] : origin[found.end(1)]]
    if label in _ENGLISH_ALIASES and printed_label.casefold() == label:
        return None
    if english and len(label) <= len(english):
        return None
    loinc = _ALIASES[label]
    tail = line[origin[found.end()] :]
    kind, aside = _same_test_bracket(loinc, tail)
    if kind in ("conflict", "other"):
        return "conflict" if kind == "conflict" else "refused"
    qualified = False
    if aside:
        qualified = _fold(" ".join(aside[1].split()))[0] in _SAME_TEST.get(loinc, ())
        tail = tail[aside.end() :]
    else:
        word = re.match(r"\s+([^\W\d_]+)(?=\s|:|$)", tail)
        if word and _fold(word[1])[0] in _SAME_TEST.get(loinc, ()):
            qualified = True
            tail = tail[word.end() :]
    if loinc in _NEEDS_QUALIFIER and not qualified:
        return "refused"
    return _Label(loinc, tail, english=False)


def _strict_row(label: _Label, printed: str | None) -> dict | None:
    tail = label.tail
    if printed and label.english:
        tail = re.sub(rf"^\s*{re.escape(printed)}(?=\s)", "", tail)
    tail = re.sub(r"^(?:[\s:]|\.{2,})*", "", tail)
    shape = _STRICT[label.english].fullmatch(tail)
    if not shape:
        return None
    if label.english and any(_grouped(shape[key]) for key in ("value", "low", "high")):
        return None
    if shape["low"] and not (
        _number(shape["low"], label.english) < _number(shape["high"], label.english)
    ):
        return None
    loinc = _unit_code(label.loinc, shape["unit"])
    if not loinc or (printed and loinc != printed):
        return None
    if shape["range_unit"] and normalize_unit(shape["range_unit"]) != normalize_unit(shape["unit"]):
        return None
    return {
        "loinc": loinc,
        "value": shape["value"],
        "unit": shape["unit"],
        "low": shape["low"],
        "high": shape["high"],
    }


def _main_row(line: str, label: str | None, code: re.Match, printed: str | None) -> dict | None:
    tail = line[len(label) :] if label else line[code.end() :]
    if printed:
        tail = tail.replace(printed, "", 1)
    tail = tail.strip(" :\t")
    candidate = re.match(
        rf"({_NUMBER})\s+(?:(?:H|L|HIGH|LOW|\*{{1,2}})\s+)?"
        rf"([^\s]+)(?:\s+({_NUMBER})\s*[-–]\s*({_NUMBER}))?",
        tail,
        re.IGNORECASE,
    )
    if not candidate or _grouped(candidate[1]):
        return None
    return {
        "loinc": printed or _ALIASES[label],
        "value": candidate[1],
        "unit": candidate[2],
        "low": candidate[3],
        "high": candidate[4],
    }


def _plain_code_line(line: str) -> bool:
    return (
        line.isascii()
        and not re.search(r"[()\[\]{}]", line)
        and not _FALLBACK_WORDS.search(_fold(line)[0])
    )


def _codes_conflict(named: str, printed: str) -> bool:
    return named != printed and not any({named, printed} <= family for family in _RELATED_CODES)


@dataclass(frozen=True)
class DraftRows:
    rows: list[LabReviewRow]
    evidence: dict[str, dict]
    conflicts: list[str]
    refused: list[str]


def draft_rows(pages: list[LabDocumentPage]) -> DraftRows:
    rows, evidence, conflicts, refused = [], {}, [], []
    for page in pages:
        for number, raw in enumerate(page.text.splitlines(), 1):
            line = " ".join(raw.split())
            where = f"Page {page.page}, line {number}"
            code = re.search(r"\b(\d{1,7}-\d)\b", line)
            printed = code[1] if code and code[1] in MARKER_CATALOG else None
            english = _english_label(line)
            label: _Label | str | None = _localized_label(line, english)
            if label is not None:
                english = None
            elif english:
                named = _ALIASES[english]
                kind, aside = _same_test_bracket(named, line[len(english) :])
                if kind == "conflict" or (printed and _codes_conflict(named, printed)):
                    conflicts.append(where)
                    continue
                if kind == "same":
                    label = _Label(named, line[len(english) + aside.end() :], english=True)
            if label == "conflict":
                conflicts.append(where)
                continue
            if label == "refused":
                refused.append(where)
                continue
            if isinstance(label, _Label):
                if printed and _codes_conflict(label.loinc, printed):
                    conflicts.append(where)
                    continue
                drafted = _strict_row(label, printed)
            elif english or (printed and _plain_code_line(line)):
                drafted = _main_row(line, english, code, printed)
            elif printed:
                refused.append(where)
                continue
            else:
                continue
            if not drafted:
                if english or label:
                    refused.append(where)
                continue
            row_id = f"p{page.page}-l{number}"
            rows.append(
                LabReviewRow(
                    row_id=row_id,
                    loinc=drafted["loinc"],
                    marker_name=MARKER_CATALOG[drafted["loinc"]].name,
                    value=drafted["value"].replace("≤", "<=").replace("≥", ">="),
                    unit=drafted["unit"],
                    reference_low=drafted["low"] or "",
                    reference_high=drafted["high"] or "",
                )
            )
            evidence[row_id] = {"source_page": page.page, "source_excerpt": line[:2000]}
    return DraftRows(rows, evidence, conflicts, refused)


def _csv_document(content: bytes) -> ExtractedDocument:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("Save the CSV as UTF-8 before importing it.") from exc
    if "\x00" in text:
        raise ValueError("The CSV contains invalid binary data.")
    try:
        dialect = csv.Sniffer().sniff(text[:8192], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    reader = csv.DictReader(io.StringIO(text), dialect=dialect)
    headers = [h.strip().lower() for h in reader.fieldnames or []]
    if len(set(headers)) != len(headers) or not headers or any(h not in FIELDS for h in headers):
        raise ValueError(
            "CSV headers must use the lab template, with no repeated or unknown columns."
        )
    reader.fieldnames = headers
    rows, evidence = [], {}
    for cells in reader:
        if None in cells:
            raise ValueError(f"CSV row {reader.line_num} has too many columns.")
        if not any(cells.values()):
            continue
        row_id = f"csv-{reader.line_num}"
        rows.append(
            LabReviewRow(row_id=row_id, **{k: (cells.get(k) or "").strip() for k in FIELDS})
        )
        evidence[row_id] = {
            "source_page": 1,
            "source_excerpt": " | ".join(v or "" for v in cells.values()),
        }
        if len(rows) > MAX_ROWS:
            raise ValueError(f"Import at most {MAX_ROWS} results at a time.")
    if not rows:
        raise ValueError("The CSV has no result rows.")
    return ExtractedDocument(
        [LabDocumentPage(page=1, text=text[:MAX_TEXT], method="csv")],
        rows,
        ["Check every value, unit, sample date and lab range before confirming."],
        evidence,
    )


def _run(command: list[str], deadline: float) -> str:
    if deadline <= time.monotonic():
        raise ValueError("This PDF took too long to read. Split it into smaller documents.")
    try:
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    except FileNotFoundError as exc:
        raise RuntimeError(
            "Local PDF tools are unavailable. Install Poppler and Tesseract."
        ) from exc
    output = bytearray()
    command_deadline = min(deadline, time.monotonic() + 20)
    try:
        assert process.stdout is not None
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)
            while selector.get_map():
                if time.monotonic() >= command_deadline:
                    raise ValueError(
                        "This PDF took too long to read. Split it into smaller documents."
                    )
                for key, _ in selector.select(timeout=0.1):
                    chunk = os.read(key.fileobj.fileno(), 65536)
                    if not chunk:
                        selector.unregister(key.fileobj)
                        break
                    output.extend(chunk)
                    if len(output) > MAX_TEXT * 4:
                        raise ValueError(
                            "The document contains too much text. Split it into smaller files."
                        )
        try:
            result = process.wait(timeout=max(0.01, command_deadline - time.monotonic()))
        except subprocess.TimeoutExpired as exc:
            raise ValueError(
                "This PDF took too long to read. Split it into smaller documents."
            ) from exc
        if result:
            raise ValueError("The PDF could not be read. Export an unlocked PDF or use CSV.")
    finally:
        if process.poll() is None:
            process.kill()
        process.wait()
        if process.stdout:
            process.stdout.close()
    return output.decode("utf-8", errors="replace")


def _pdf_document(content: bytes) -> ExtractedDocument:
    if not content.startswith(b"%PDF-"):
        raise ValueError("This file does not contain a PDF.")
    deadline = time.monotonic() + 90
    pages: list[LabDocumentPage] = []
    with tempfile.TemporaryDirectory(prefix="healthsave-lab-") as directory:
        source = Path(directory) / "source.pdf"
        source.write_bytes(content)
        info = _run(["pdfinfo", str(source)], deadline)
        match = re.search(r"^Pages:\s+(\d+)", info, re.MULTILINE)
        if not match or not 1 <= int(match[1]) <= MAX_PAGES:
            raise ValueError(f"Import a PDF with 1–{MAX_PAGES} pages.")
        if re.search(r"^Encrypted:\s+yes", info, re.MULTILINE):
            raise ValueError("Export an unlocked PDF before importing it.")
        for page in range(1, int(match[1]) + 1):
            text = _run(
                [
                    "pdftotext",
                    "-f",
                    str(page),
                    "-l",
                    str(page),
                    "-layout",
                    "-enc",
                    "UTF-8",
                    str(source),
                    "-",
                ],
                deadline,
            )
            method = "text"
            if len(text.strip()) < 30:
                if not shutil.which("tesseract"):
                    raise RuntimeError("Scanned PDFs require local Tesseract OCR.")
                image = str(Path(directory) / f"page-{page}")
                _run(
                    [
                        "pdftoppm",
                        "-f",
                        str(page),
                        "-l",
                        str(page),
                        "-singlefile",
                        "-scale-to",
                        "1800",
                        "-png",
                        str(source),
                        image,
                    ],
                    deadline,
                )
                text = _run(["tesseract", image + ".png", "stdout", "--psm", "6"], deadline)
                method = "ocr"
            pages.append(LabDocumentPage(page=page, text=text.strip(), method=method))
            if sum(len(p.text) for p in pages) > MAX_TEXT:
                raise ValueError("The PDF contains too much text. Split it into smaller files.")
    drafted = draft_rows(pages)
    rows, evidence, conflicts = drafted.rows, drafted.evidence, drafted.conflicts
    if len(rows) > MAX_ROWS:
        raise ValueError(f"Import at most {MAX_ROWS} results at a time.")
    warnings = []
    if not rows:
        names_found = drafted.refused or drafted.conflicts
        warnings.append(NAMES_REFUSED_MESSAGE if names_found else NO_ROWS_MESSAGE)
    warnings += [
        "Extraction is a draft, not a verified result. Compare every field with the original PDF.",
        "Enter the sample date and performing lab. Add missing markers manually.",
        "Some results may not be detected. Check that every result you want is included.",
    ]
    if conflicts:
        warnings.append(
            "Skipped lines with conflicting test names and LOINC codes: "
            + "; ".join(conflicts)
            + ". Check the original and enter the correct test manually."
        )
    if any(p.method == "ocr" for p in pages):
        warnings.append(
            "Local OCR was used. Pay particular attention to decimal points, signs and units."
        )
    return ExtractedDocument(pages, rows, warnings, evidence)


def extract_document(content: bytes, file_name: str) -> ExtractedDocument:
    if not content or len(content) > MAX_DOCUMENT_BYTES:
        raise ValueError("Choose a non-empty file no larger than 5 MB.")
    extension = Path(file_name).suffix.lower()
    if extension == ".csv":
        try:
            return _csv_document(content)
        except csv.Error as exc:
            raise ValueError(
                "The CSV has an invalid or oversized field. Use the lab template."
            ) from exc
    if extension == ".pdf":
        return _pdf_document(content)
    raise ValueError("Choose a CSV or PDF file.")


def validate_review(rows: list[LabReviewRow], *, now: datetime | None = None) -> LabCsvParse:
    if not rows or len(rows) > MAX_ROWS:
        raise ValueError(f"Review between 1 and {MAX_ROWS} results.")
    if any(not r.confirmed for r in rows):
        raise ValueError("Explicitly confirm every result before saving.")
    if len({r.row_id for r in rows}) != len(rows):
        raise ValueError("Each reviewed row must have a unique identity.")
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=FIELDS)
    writer.writeheader()
    for row in rows:
        writer.writerow({key: getattr(row, key) for key in FIELDS})
    parsed = parse_lab_csv(
        out.getvalue().encode(),
        owner_id=DEFAULT_OWNER_ID,
        file_name="reviewed.csv",
        now=now or datetime.now(UTC),
    )
    # A confirmation must not silently drop rows with different ranges or labels.
    if parsed.duplicates_collapsed:
        raise ValueError(
            "Repeated results share a lab, test and sample date. Keep one reviewed row."
        )
    return parsed
