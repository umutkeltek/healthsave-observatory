"""Lab report names in pt-BR, es, de and fr. Made-up values; no patient data."""

import random
import shutil
import subprocess
import zlib
from collections import defaultdict

import pytest
from normalization import lab_documents, lab_names
from normalization.lab_documents import (
    NAMES_REFUSED_MESSAGE,
    NO_ROWS_MESSAGE,
    extract_document,
)
from normalization.labs import MARKER_CATALOG

from tests.test_lab_document_review import pdf_bytes, text_pdf

HEADER = "Synthetic report - not a patient"


def read(monkeypatch, lines: list[str], *, main_only: bool = False):
    def run(command, deadline):
        if command[0] == "pdfinfo":
            return "Pages: 1\n"
        if command[0] == "pdftotext":
            return "\n".join([HEADER, *lines])
        raise AssertionError(command)

    with monkeypatch.context() as patch:
        patch.setattr(lab_documents, "_run", run)
        if main_only:
            patch.setattr(lab_documents, "add_localized_rows", lambda *args: False)
        return lab_documents._pdf_document(b"%PDF-1.4")


def table(document):
    return [(r.loinc, r.value, r.unit, r.reference_low, r.reference_high) for r in document.rows]


def found(monkeypatch, lines: list[str]):
    return table(read(monkeypatch, lines))


def main_found(monkeypatch, lines: list[str]):
    return table(read(monkeypatch, lines, main_only=True))


def unfiltered(monkeypatch, lines: list[str]):
    with monkeypatch.context() as patch:
        patch.setattr(lab_documents, "_unsure", lambda *args: False)
        return found(monkeypatch, lines)


PT_BR = [
    "HEMOGLOBINA GLICADA (HbA1c) 5,4 % 4,0 a 5,6",
    "GLICOSE 92 mg/dL 70 a 99",
    "Hemoglobina 14,1 g/dL 13,5 a 17,5",
    "Hematócrito 42,0 % 39,0 a 50,0",
    "Colesterol total 180 mg/dL",
    "Colesterol HDL 55 mg/dL",
    "Colesterol LDL (calculado) ........: 100 mg/dL",
    "Creatinina 0,90 mg/dL 0,70 até 1,30",
    "TSH ultrassensível 2,10 µUI/mL 0,45 a 4,50",
    "T4 Livre 1,20 ng/dL 0,70 a 1,80",
    "Leucócitos 6.500 /mm³ 4.000 a 11.000",
]
DE = [
    "Hämoglobin 14,2 g/dl 13,5 bis 17,5",
    "Leukozyten 6,8 /nl 4,0 - 10,0",
    "Thrombozyten 250 Tsd/µl 150 - 400",
    "Gesamtcholesterin 190 mg/dl",
    "Kreatinin 0,9 mg/dl 0,7 bis 1,2",
    "GPT (ALT) 22 U/l 10 - 50",
    "Freies T4 1,3 ng/dl 0,9 - 1,7",
]
ES = [
    "Hemoglobina glicosilada 5,3 % 4,0 a 5,6",
    "Glucosa 88 mg/dL 70 - 110",
    "Colesterol HDL 52 mg/dL",
    "Triglicéridos 110 mg/dL 0 a 150",
    "Plaquetas 230 10^3/µL 150 a 450",
    "Hierro 90 µg/dL 60 a 170",
]
FR = [
    "Hémoglobine 13,8 g/dL 12,0 à 16,0",
    "Glycémie 0,95 g/L 0,70 à 1,10",
    "Cholestérol LDL calculé 1,10 g/L",
    "Créatinine 8,5 mg/L 6,0 à 12,0",
    "Ferritine 85 µg/L 20 à 250",
    "ASAT 24 UI/L 5 à 40",
]


def test_portuguese_report_names(monkeypatch):
    assert found(monkeypatch, PT_BR) == [
        ("4548-4", "5,4", "%", "4,0", "5,6"),
        ("2345-7", "92", "mg/dL", "70", "99"),
        ("718-7", "14,1", "g/dL", "13,5", "17,5"),
        ("4544-3", "42,0", "%", "39,0", "50,0"),
        ("2093-3", "180", "mg/dL", "", ""),
        ("2085-9", "55", "mg/dL", "", ""),
        ("2160-0", "0,90", "mg/dL", "0,70", "1,30"),
        ("3016-3", "2,10", "µUI/mL", "0,45", "4,50"),
        ("3024-7", "1,20", "ng/dL", "0,70", "1,80"),
    ]


def test_german_report_names(monkeypatch):
    rows = found(monkeypatch, DE)
    assert [row[0] for row in rows] == [
        "718-7",
        "6690-2",
        "777-3",
        "2093-3",
        "2160-0",
        "1742-6",
        "3024-7",
    ]
    assert rows[0][3:] == ("13,5", "17,5")


def test_spanish_report_names(monkeypatch):
    assert [row[0] for row in found(monkeypatch, ES)] == [
        "4548-4",
        "2345-7",
        "2085-9",
        "2571-8",
        "777-3",
        "2498-4",
    ]


def test_french_report_names(monkeypatch):
    assert found(monkeypatch, FR) == [
        ("718-7", "13,8", "g/dL", "12,0", "16,0"),
        ("2345-7", "0,95", "g/L", "0,70", "1,10"),
        ("13457-7", "1,10", "g/L", "", ""),
        ("2160-0", "8,5", "mg/L", "6,0", "12,0"),
        ("2276-4", "85", "µg/L", "20", "250"),
        ("1920-8", "24", "UI/L", "5", "40"),
    ]


def test_layout_and_unit_choice(monkeypatch):
    assert [
        row[0]
        for row in found(
            monkeypatch,
            [
                "• TGO 22 U/L 5 a 40",
                "2. Glicose: 90 mg/dL",
                "Glicose....: 92 mg/dL",
                "Glicose ....: 93 mg/dL",
                "Glicose 5,1 mmol/L",
                "Hemoglobina glicada 37 mmol/mol",
                "Colesterol LDL calculado 100 mg/dL",
                "LDL-Cholesterin berechnet 102 mg/dl",
                "Leucócitos 6500 /mm³ 4000 a 11000",
                "Hemoglobina 14 g/dL 12 a 16 g/dL",
                "25-OH Vitamina D3 30 ng/mL",
            ],
        )
    ] == [
        "1920-8",
        "2345-7",
        "2345-7",
        "2345-7",
        "14749-6",
        "59261-8",
        "13457-7",
        "13457-7",
        "6690-2",
        "718-7",
        "1989-3",
    ]


def test_portuguese_urate_and_total_ck_are_drafts(monkeypatch):
    document = read(
        monkeypatch,
        [
            "ÁCIDO ÚRICO 5,2 mg/dL 3,5 a 7,2",
            "CREATINOQUINASE TOTAL (CK) 120 U/L 30 a 200",
            "CK TOTAL 130 U/L",
        ],
    )
    assert table(document) == [
        ("3084-1", "5,2", "mg/dL", "3,5", "7,2"),
        ("2157-6", "120", "U/L", "30", "200"),
        ("2157-6", "130", "U/L", "", ""),
    ]
    assert all(not row.confirmed for row in document.rows)


@pytest.mark.parametrize(
    "line",
    [
        "Ácido úrico urinário 5,2 mg/dL",
        "Ácido úrico 5,2 mg/dL (urina)",
        "Ácido úrico 5,2 mmol/L",
        "Ácido úrico 120 U/L",
        "Creatinoquinase total (CK-MB) 15 U/L",
        "Creatinoquinase total 120 mg/dL",
        "CK total 1.250 U/L",
        "CK-MB 15 U/L",
    ],
)
def test_no_urine_molar_or_isoenzyme_substitution(monkeypatch, line):
    assert found(monkeypatch, [line]) == []


EARLIER_LINES = [
    "CK-MB 15 U/L",
    "Glicose pós-prandial 120 mg/dL",
    "Glicose 1 hora 150 mg/dL",
    "Colesterol não-HDL 130 mg/dL",
    "Colesterol VLDL 24 mg/dL",
    "Creatinina urinária 80 mg/dL",
    "Proteína C reativa ultrassensível 0,8 mg/L",
    "T4 total 8,0 µg/dL",
    "Ferro (Hemoglobina) 80 µg/dL",
    "Glykiertes Hämoglobin 5,6 g/dL",
    "Leucócitos 6.500 /mm³",
    "Bilirrubina total 0,8 mg/dL",
    "Glicose 2345-7 90 mg/dL 70 a 99",
    "2345-7 Glucose 90 mg/dL",
    "Hemoglobina 2276-4 12 ng/mL",
    "Créatinine 75 µmol/L",
    "Creatinina (urina) 80 mg/dL",
    "Creatinine (urine) 80 mg/dL",
    "Glicose (pós-prandial) 120 mg/dL",
    "LDL-Cholesterin (direkt) 102 mg/dL",
    "Colesterol LDL 100 mg/dL",
    "25-OH Vitamina D (D2 + D3) 30 ng/mL",
    "25-OH Vitamin D (D2 + D3) 30 ng/mL",
    "25-hidroxivitamina D 30 ng/mL",
    "1,25-OH Vitamina D 32 pg/mL",
    "1,25-OH Vitamin D 32 pg/mL",
    "Leucócitos 6 /campo",
    "Hématies 10 /champ",
    "Créatinine 70 à 100 µmol/L",
    "HDL cholestérol 50 à 60 mg/dL",
    "LDL cholestérol 1,10 g/L",
    "Ferritina 2276-4 1.250 ng/mL",
    "Ferritin 2276-4 1,250 ng/mL",
    "Leucócitos 6500 /mm³ 4.000 a 11.000",
    "Leucócitos 6500 /mm³ 4000 a 11 000",
    "Hemoglobin (Ferritin) 2276-4 12 ng/mL",
    "White blood cells 6 500 /uL",
    "Colesterol LDL (Friedewald) 100 mg/dL",
    "Hemoglobin (HGB) 14 g/dL",
    "Creatinina 80 mg/dL (urina 24h)",
    "Glicose 140 mg/dL (pós-prandial)",
    "HbA1c (Hemoglobina glicada) 4 a 6 %",
    "Hemoglobin (HGB) 13 to 17 g/dL",
    "Hemoglobina 14 g/dL 120 a 160 g/L",
    "Leucócitos 6500 /mm³ 0 a 11 000,0",
    "Glicose 92 mg/dL 70 a 99 jejum",
    "Glicose 92 a 99 mg/dL",
    "TSH 1.234 mIU/L",
    "Creatinine 1.250 mg/dL",
    "1. Ferritin 12 ng/mL",
    "Ferritin ....: 12 ng/mL",
    "Glicose 2 h mg/dL 70 a 99",
    "Glucosa 2 h mg/dL 70 a 99",
    "Glukose 2 h mg/dL 70 bis 99",
    "Glycémie 2 h mg/dL 70 à 99",
    "LDL-Cholesterin[direkt] 13457-7 100 mg/dL",
    "Créatinine[urine] 2160-0 80 mg/dL",
    "Glicose 5.5 mmol/L",
    "Glucosa 5,5 mmol/L 3.9 a 6.1",
    "Glukose 5,5 mmol/L 6,1 bis 3,9",
    "Glicose 92 mg/dL 99 a 70",
    "Glicose 2345-7 90 mg/dL",
    "Glicose H 90 mg/dL",
    "Glicose 90 H mg/dL",
    "Glucosa (ayunas) 2345-7 90 mg/dL",
    "Serum [x] 2345-7 90 mg/dL",
    "Glykämie 2345-7 90 mg/dL",
    "HGB (Hemoglobin) 139 g/L",
    "Vitamin B12 432 pg/mL 180-1,200",
    "Glucose (Glicose) 2 h mg/dL 70-99",
    "Glucose (Glucosa) 2 h mg/dL 70-99",
    "Glucose (Glukose) 2 h mg/dL 70-99",
    "Glucose (Glycémie) 2 h mg/dL 70-99",
    "HbA1c (Hemoglobina glicada) 5,4 % 4,0-5,6",
    "LDL cholesterol (LDL-Cholesterin) 110 mg/dL",
    "2345-7 90 mg/dL 70–99",
    "2498-4 75 µg/dL 50-170",
    "Glicose (jejum) 92 mg/dL",
    "Colesterol LDL calculado (Friedewald) 100 mg/dL",
    "Glicose 92 mg/dL 2345-7",
    "Glicose <92 mg/dL",
]


@pytest.mark.parametrize("line", EARLIER_LINES)
def test_earlier_lines_give_no_row_or_mains_result(monkeypatch, line):
    assert found(monkeypatch, [line]) == main_found(monkeypatch, [line])


ENGLISH = [
    "Hemoglobin 13.9 g/dL 13.0-17.0",
    "HbA1c 5.4 % 4.0-5.6",
    "Total cholesterol 190 mg/dL",
    "LDL cholesterol 110 mg/dL 0-130",
    "TSH 2.1 mIU/L 0.4-4.0",
    "25-OH Vitamin D 32 ng/mL 30-100",
    "Ferritin <=12 ng/mL 20-200",
    "Glucose 14749-6 5.2 mmol/L 3.9-5.6",
    "Ferritin 12 H ng/mL 20-200",
    "HbA1c 39 mmol/mol 20-42",
    "Vitamin D (25-OH) 32 ng/mL",
    "Hemoglobin 2276-4 12 ng/mL 20-200",
    "HbA1c 59261-8 42 mmol/mol 20-42",
    "ALT 22 U/L 5-40",
    "AST 19 U/L 5-40",
    "Platelets 250 10^3/uL 150-400",
    "Red blood cells 4.8 10^12/L 4.2-5.6",
    "White blood cells 6.8 10^9/L 4.0 – 10.0",
    "White blood cells 6 500 /uL",
    "Hematocrit 42 % 39-50",
    "CRP <0.5 mg/L 0-5",
    "Creatinine 75 umol/L 60-110",
    "Iron: 90 ug/dL 60-170",
    "Iron 90",
    "Vitamin B12 450 pg/mL 200-900",
    "Free T4 1.2 ng/dL 0.9-1.7",
    "Triglycerides 120 mg/dL",
    "HDL cholesterol 55 mg/dL",
    "GLUCOSE 90 MG/DL",
    "Glucose fasting 90 mg/dL",
    "2345-7 Glucose 90 mg/dL",
    "2276-4 12 ng/mL 20-200",
    "Ferritin 12 ng/mL 20 - 200 see note",
    "Ferritin 12 L ng/mL",
    "Ferritin 12 ** ng/mL 20-200",
    "Ferritin 5,2 ng/mL",
    "Glucose 5,2 mmol/L",
    "Hemoglobin (HGB) 14 g/dL",
    "Hemoglobin (HGB) 13 to 17 g/dL",
    "HbA1c (Hemoglobina glicada) 4 a 6 %",
    "Creatinine (urine) 80 mg/dL",
    "Creatinine 80 mg/dL (urine 24h)",
    "1,25-OH Vitamin D 32 pg/mL",
    "25-OH Vitamin D (D2 + D3) 30 ng/mL",
    "Hemoglobin (Ferritin) 2276-4 12 ng/mL",
    "LDL cholesterol (direct) 102 mg/dL",
    "LDL cholesterol (calculated) 102 mg/dL",
    "Ferritin 2276-4 1,250 ng/mL",
    "Ferritin 1,250 ng/mL",
    "Ferritin 1.250 ng/mL",
    "TSH 1.234 mIU/L",
    "Creatinine 1.250 mg/dL",
    "1. Ferritin 12 ng/mL",
    "Ferritin ....: 12 ng/mL",
    "- Glucose 90 mg/dL",
    "Glucose: 90 mg/dL",
    "Hemoglobin 14 g/dL 12 to 16",
    "Glucose 90 mg/dL 70-99 mg/dL",
    "Platelets 250 x10^9/L 150-400",
    "HGB (Hemoglobin) 139 g/L",
    "Vitamin B12 432 pg/mL 180-1,200",
    "Glucose 2 h mg/dL 70-99",
    "2345-7 90 mg/dL",
    "Serum glucose 2345-7 90 mg/dL",
    "Sample got 2345-7 90 mg/dL",
    "Glucose 90 mg/dL 99-70",
    "Glucose 5.5 mmol/L 6.1-3.9",
    "Ferritin[serum] 12 ng/mL",
    "(fasting) 2345-7 90 mg/dL",
    "TSH 1. 234 mIU/L",
    "1. TSH 1.234 mIU/L",
]


def test_english_lines_match_main_exactly(monkeypatch):
    assert len(ENGLISH) == 9 + 62
    for line in ENGLISH:
        assert found(monkeypatch, [line]) == main_found(monkeypatch, [line]), line
    together = read(monkeypatch, ENGLISH)
    alone = read(monkeypatch, ENGLISH, main_only=True)
    assert table(together) == table(alone)
    assert together.warnings == alone.warnings


ENGLISH_DROPPED = [
    "White blood cells 6 500 /uL",
    "Ferritin 1 250 ng/mL",
    "ALT 1 250U/L",
    "White blood cells 6.8 10^9/L 4 000-11 000",
    "Ferritin 12 ng/mL 20 - 200 see note",
    "Creatinine 80 mg/dL (urine 24h)",
    "Creatinine 80 mg/dL urine",
    "Hemoglobin 14 g/dL 12 to 16",
    "Glucose 90 mg/dL 70-99 mmol/L",
    "Hemoglobin 14 N/A",
    "Hemoglobin 14 g/dL(12-16)",
    "Glucose 2 h mg/dL 70-99",
    "Glucose 2 hr mg/dL",
    "Glucose 2 hours mg/dL 70-99",
    "Ferritin 12 h ng/mL",
    "Glucose 90 mg/dL 99-70",
    "Glucose 5.5 mmol/L 6.1-3.9",
    "Ferritin 1,250 ng/mL",
    "Ferritin 2276-4 1,250 ng/mL",
    "Vitamin B12 432 pg/mL 180-1,200",
    "Glucose 90 mg/dL 70 to " + "9" * 81,
    "Creatinine 1 mg/dL 0 a 1,250",
    "Creatinine 1,250 mg/dL",
    "HDL cholesterol 1,250 mg/dL 40-60",
    "Glucose 110 mg/dL(H) 70-99",
    "Glucose 110 mg/dL 70-99 (see note)",
]


@pytest.mark.parametrize("line", ENGLISH_DROPPED)
def test_unsure_english_lines_are_dropped(monkeypatch, line):
    assert unfiltered(monkeypatch, [line]) != []
    assert found(monkeypatch, [line]) == []
    assert read(monkeypatch, [line]).warnings[0] == NAMES_REFUSED_MESSAGE


def test_english_lines_that_keep_their_row(monkeypatch):
    lines = [
        "Ferritin 12 low ng/mL 20-200",
        "Glucose 115 high mg/dL 70-99",
        "Platelets 250 x10^9/L 150-400 10*3/uL",
        "• 2345-7 90 mg/dL",
        "Glucose 110 mg/dL 70-99 H",
        "Glucose 90 mg/dL 70-99 mg/dL",
        "Hemoglobin 14 g/dL 14-14",
        "HbA1c 5.4 % 4.0-5.6",
        "Ferritin <=12 ng/mL 20-200",
        "Glucose 110 mg/dL 70-99 (H)",
        "Ferritin 12 ng/mL 20-200 (L)",
        "Glucose 110 mg/dL 70-99 (H*)",
        "Glucose 40 mg/dL 70-99 (LL)",
        "Glucose 110 mg/dL 70-99 ↑",
        "Ferritin 12 ng/mL 20-200 ↓",
        "TSH 2.1 m[IU]/L 0.4-4.0",
        "TSH 2.1 u[IU]/mL 0.4-4.0",
    ]
    assert found(monkeypatch, lines) == unfiltered(monkeypatch, lines)
    assert found(monkeypatch, lines) == [
        ("2276-4", "12", "ng/mL", "20", "200"),
        ("2345-7", "115", "mg/dL", "70", "99"),
        ("777-3", "250", "x10^9/L", "150", "400"),
        ("2345-7", "90", "mg/dL", "", ""),
        ("2345-7", "110", "mg/dL", "70", "99"),
        ("2345-7", "90", "mg/dL", "70", "99"),
        ("718-7", "14", "g/dL", "14", "14"),
        ("4548-4", "5.4", "%", "4.0", "5.6"),
        ("2276-4", "<=12", "ng/mL", "20", "200"),
        ("2345-7", "110", "mg/dL", "70", "99"),
        ("2276-4", "12", "ng/mL", "20", "200"),
        ("2345-7", "110", "mg/dL", "70", "99"),
        ("2345-7", "40", "mg/dL", "70", "99"),
        ("2345-7", "110", "mg/dL", "70", "99"),
        ("2276-4", "12", "ng/mL", "20", "200"),
        ("3016-3", "2.1", "m[IU]/L", "0.4", "4.0"),
        ("3016-3", "2.1", "u[IU]/mL", "0.4", "4.0"),
    ]


FLAG_LINES = [
    ("Glucose 410 mg/dL 70-99 HH", ("2345-7", "410", "mg/dL", "70", "99")),
    ("Glucose 38 mg/dL 70-99 LL", ("2345-7", "38", "mg/dL", "70", "99")),
    ("Glucose 110 mg/dL 70-99 (High)", ("2345-7", "110", "mg/dL", "70", "99")),
    ("Glucose 40 mg/dL 70-99 (Low)", ("2345-7", "40", "mg/dL", "70", "99")),
    ("Glucose 110 mg/dL 70-99 H*", ("2345-7", "110", "mg/dL", "70", "99")),
    ("Glucose 40 mg/dL 70-99 L*", ("2345-7", "40", "mg/dL", "70", "99")),
    ("Glucose 110 mg/dL 70-99 high", ("2345-7", "110", "mg/dL", "70", "99")),
    ("Glucose 40 mg/dL 70-99 LOW", ("2345-7", "40", "mg/dL", "70", "99")),
    ("Glucose 110 mg/dL 70-99 (HH)", ("2345-7", "110", "mg/dL", "70", "99")),
    ("Glucose 40 mg/dL 70-99 (L)", ("2345-7", "40", "mg/dL", "70", "99")),
    ("Ferritin 12 ng/mL 20-200 (L*)", ("2276-4", "12", "ng/mL", "20", "200")),
    ("Ferritin 900 ng/mL HH", ("2276-4", "900", "ng/mL", "", "")),
]
FLAGS_STILL_DROPPED = [
    "Glucose 110 mg/dL 70-99 see note",
    "Glucose 110 mg/dL 70-99 (see note)",
    "Glucose 110 mg/dL 70-99 (hh)",
    "Glucose 110 mg/dL 70-99 h*",
    "Glucose 110 mg/dL 70-99 (H",
    "Glucose 110 mg/dL 70-99 Higher",
    "Glucose 110 mg/dL 70-99 HHH",
]


def ocr_read(monkeypatch, lines: list[str]):
    def run(command, deadline):
        if command[0] == "pdfinfo":
            return "Pages: 1\n"
        if command[0] == "pdftotext":
            return ""
        if command[0] == "pdftoppm":
            return ""
        if command[0] == "tesseract":
            return "\n".join([HEADER, *lines])
        raise AssertionError(command)

    with monkeypatch.context() as patch:
        patch.setattr(lab_documents, "_run", run)
        patch.setattr(lab_documents.shutil, "which", lambda name: "/usr/bin/" + name)
        return lab_documents._pdf_document(b"%PDF-1.4")


@pytest.mark.parametrize(("line", "row"), FLAG_LINES)
def test_flag_words_keep_mains_row(monkeypatch, line, row):
    assert found(monkeypatch, [line]) == unfiltered(monkeypatch, [line]) == [row]
    scanned = ocr_read(monkeypatch, [line])
    assert scanned.pages[0].method == "ocr"
    assert table(scanned) == [row]


@pytest.mark.parametrize("line", FLAGS_STILL_DROPPED)
def test_other_trailing_words_still_drop(monkeypatch, line):
    assert unfiltered(monkeypatch, [line]) != []
    assert found(monkeypatch, [line]) == []
    assert table(ocr_read(monkeypatch, [line])) == []


def test_flag_lines_only_drop_as_a_document(monkeypatch):
    lines = [line for line, _ in FLAG_LINES] + FLAGS_STILL_DROPPED
    assert_only_drops(monkeypatch, lines)
    assert found(monkeypatch, lines) == [row for _, row in FLAG_LINES]


@pytest.mark.parametrize(
    "line",
    [
        "ALT (SGPT) 1 250U/L",
        "Hemoglobin (HGB) 14 N/A",
        "Hemoglobin (Hb) 14 g/dL(12-16)",
        "HbA1c (A1c) 42 mmol/mol 20-42",
        "Hemoglobin (HGB) 14 g/dL",
    ],
)
def test_bracketed_english_lines_still_give_no_row(monkeypatch, line):
    assert found(monkeypatch, [line]) == []


def assert_only_drops(monkeypatch, lines):
    kept = {row.row_id: row for row in read(monkeypatch, lines).rows}
    with monkeypatch.context() as patch:
        patch.setattr(lab_documents, "_unsure", lambda *args: False)
        main = {row.row_id: row for row in read(monkeypatch, lines).rows}
    assert all(main.get(row_id) == row for row_id, row in kept.items()), lines


def test_the_filter_only_removes_rows(monkeypatch):
    lines = ENGLISH + ENGLISH_DROPPED + EARLIER_LINES
    for line in lines:
        assert found(monkeypatch, [line]) in ([], unfiltered(monkeypatch, [line])), line
    assert_only_drops(monkeypatch, lines[:200])
    assert_only_drops(monkeypatch, lines[200:])


@pytest.mark.parametrize("dropped", ENGLISH_DROPPED[-5:])
def test_a_dropped_line_is_not_read_again_by_the_local_pass(monkeypatch, dropped):
    assert found(monkeypatch, [dropped, "Glicose 92 mg/dL"]) == [("2345-7", "92", "mg/dL", "", "")]
    assert read(monkeypatch, [dropped]).warnings[0] == NAMES_REFUSED_MESSAGE


@pytest.mark.parametrize("english", [248, 249, 250])
def test_dropped_lines_count_toward_the_row_limit(monkeypatch, english):
    lines = ["Ferritin 50 ng/mL"] * english + ["Creatinine 1,250 mg/dL", "Glicose 92 mg/dL"]
    if english == 250:
        for drafting in (found, unfiltered):
            with pytest.raises(ValueError, match="Import at most"):
                drafting(monkeypatch, lines)
        return
    assert_only_drops(monkeypatch, lines)
    main = unfiltered(monkeypatch, lines)
    assert len(main) == english + 1 + (english < 249)
    assert found(monkeypatch, lines) == [row for row in main if row[1] != "1,250"]


@pytest.mark.parametrize("field", ["value", "low", "high", "unit"])
def test_one_oversized_line_does_not_lose_the_document(monkeypatch, field):
    long = "9" * 81
    line = {
        "value": f"Glucose {long} mg/dL",
        "low": f"Glucose 90 mg/dL {long}-99",
        "high": f"Glucose 90 mg/dL 70-{long}",
        "unit": "Glucose 90 " + "x" * 81,
    }[field]
    with monkeypatch.context() as patch:
        patch.setattr(lab_documents, "_unsure", lambda *args: False)
        assert found(monkeypatch, [line, "Ferritin 12 ng/mL"]) == [
            ("2276-4", "12", "ng/mL", "", "")
        ]
    assert found(monkeypatch, [line, "Ferritin 12 ng/mL"]) == [("2276-4", "12", "ng/mL", "", "")]


def test_main_code_path_is_only_added_to():
    source = lab_documents.__file__
    with open(source, encoding="utf-8") as handle:
        text = handle.read()
    assert text.count("add_localized_rows") == 2
    assert text.count("NAMES_REFUSED_MESSAGE") == 2


def test_alias_table_names_only_catalog_markers_once():
    codes = defaultdict(set)
    for loinc, names in lab_names._LOCALIZED_NAMES.items():
        assert loinc in MARKER_CATALOG
        for name in names:
            codes[lab_names._fold(name)[0]].add(loinc)
    assert {name: c for name, c in codes.items() if len(c) > 1} == {}


def test_messages_when_no_row(monkeypatch):
    assert read(monkeypatch, ["Leucócitos 6.500 /mm³"]).warnings[0] == NAMES_REFUSED_MESSAGE
    assert read(monkeypatch, ["Hemoglobin (HGB) 14 g/dL"]).warnings[0] == NAMES_REFUSED_MESSAGE
    assert read(monkeypatch, ["2345-7 Glucose 90 mg/dL"]).warnings[0] == NAMES_REFUSED_MESSAGE
    assert read(monkeypatch, ["Colesterol LDL 100 mg/dL"]).warnings[0] == NAMES_REFUSED_MESSAGE
    assert read(monkeypatch, ["Bilirrubina total 0,8 mg/dL"]).warnings[0] == NO_ROWS_MESSAGE
    with_rows = read(monkeypatch, ["Glicose 92 mg/dL", "Leucócitos 6.500 /mm³"])
    assert NAMES_REFUSED_MESSAGE not in with_rows.warnings
    assert NO_ROWS_MESSAGE not in with_rows.warnings
    assert NO_ROWS_MESSAGE == (
        "No test names were recognised. This reader knows common test names in English, "
        "Portuguese, Spanish, German and French, and printed LOINC codes; add results with "
        "Add a result."
    )


def test_a_full_main_import_is_not_lost_to_a_local_row(monkeypatch):
    lines = ["Ferritin 50 ng/mL"] * lab_documents.MAX_ROWS + ["Glicose 92 mg/dL"]
    assert found(monkeypatch, lines) == main_found(monkeypatch, lines)
    assert len(found(monkeypatch, lines)) == lab_documents.MAX_ROWS


def test_names_found_message_for_tight_brackets_and_later_codes(monkeypatch):
    for line in ["GPT(AST) 22 U/L", "TGO(ALT) 22 U/L", "Glicose(pós-prandial) 140 mg/dL"]:
        assert read(monkeypatch, [line]).warnings[0] == NAMES_REFUSED_MESSAGE
    assert (
        read(monkeypatch, ["Reference 0-5 mg/L LOINC 1988-5"]).warnings[0] == NAMES_REFUSED_MESSAGE
    )


def test_rows_keep_document_order(monkeypatch):
    rows = read(monkeypatch, ["Glicose 92 mg/dL", "Ferritin 12 ng/mL", "Hierro 90 µg/dL"]).rows
    assert [r.loinc for r in rows] == ["2345-7", "2276-4", "2498-4"]
    assert all(not r.confirmed for r in rows)


def test_same_marker_abbreviation_in_brackets(monkeypatch):
    assert found(
        monkeypatch,
        [
            "HEMOGLOBINA GLICADA (HbA1c) 5,4 % 4,0 a 5,6",
            "Hemoglobina glicada ( A1C ) 37 mmol/mol",
            "GPT (ALT) 22 U/l 10 - 50",
            "TGO (AST) 19 U/L 5 a 40",
            "Hämoglobin (Hb) 14,2 g/dl",
        ],
    ) == [
        ("4548-4", "5,4", "%", "4,0", "5,6"),
        ("59261-8", "37", "mmol/mol", "", ""),
        ("1742-6", "22", "U/l", "10", "50"),
        ("1920-8", "19", "U/L", "5", "40"),
        ("718-7", "14,2", "g/dl", "", ""),
    ]


@pytest.mark.parametrize(
    "line",
    [
        "Hemoglobina (Ferritina) 14 g/dL",
        "Glicose (pós-prandial) 120 mg/dL",
        "HbA1c (Hemoglobina glicada) 5,4 % 4,0 a 5,6",
        "Creatinina (urina) 80 mg/dL",
        "GPT (AST) 22 U/L",
        "TGO (ALT) 19 U/L",
        "Hemoglobina (HbA1c) 5,4 %",
        "HEMOGLOBINA GLICADA (HbA1c) (A1c) 5,4 %",
        "HEMOGLOBINA GLICADA (HbA1c) 5,4 % 4,0 a 5,6 (método)",
        "GPT 22 U/L (ALT)",
    ],
)
def test_other_brackets_give_no_row(monkeypatch, line):
    assert found(monkeypatch, [line]) == []
    assert read(monkeypatch, [line]).warnings[0] == NAMES_REFUSED_MESSAGE


def test_fuzzed_lines_never_raise(monkeypatch):
    source = PT_BR + DE + ES + FR + EARLIER_LINES + ENGLISH + ENGLISH_DROPPED
    pieces = list("0123456789,.:-–()[]{}<>/%µ³ àéüçãÁ\t•*H") + [
        "até",
        "bis",
        " a ",
        "mg/dL",
        "\x00",
    ]
    chooser = random.Random(118)
    mutated = []
    for _ in range(500):
        line = chooser.choice(source)
        for _ in range(chooser.randint(1, 4)):
            at = chooser.randint(0, len(line))
            action = chooser.randrange(3)
            if action == 0:
                line = line[:at] + chooser.choice(pieces) + line[at:]
            elif action == 1:
                line = line[:at] + line[at + 1 :]
            else:
                line = line[:at] + chooser.choice(pieces) + line[at + 1 :]
        mutated.append(line)
        assert lab_names.read_line(line) in (None, "refused") or isinstance(
            lab_names.read_line(line), dict
        )
    assert_only_drops(monkeypatch, mutated[:250])
    assert_only_drops(monkeypatch, mutated[250:])
    for line in mutated:
        assert found(monkeypatch, [line]) in ([], unfiltered(monkeypatch, [line])), line


def latin1_pdf(lines: list[str]) -> bytes:
    stream = (
        b"BT /F1 14 Tf 40 740 Td "
        + b" 0 -24 Td ".join(b"(" + line.encode("cp1252") + b") Tj" for line in lines)
        + b" ET"
    )
    return pdf_bytes(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
            f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream",
        ]
    )


POPPLER = pytest.mark.skipif(not shutil.which("pdftotext"), reason="local Poppler required")
OCR_TOOLS = pytest.mark.skipif(
    not all(shutil.which(tool) for tool in ("pdftotext", "pdftoppm", "tesseract")),
    reason="local PDF and OCR tools required",
)


@POPPLER
def test_portuguese_pdf_reads_accented_names():
    extracted = extract_document(
        latin1_pdf(["Laudo sintético - não é de um paciente"] + PT_BR), "laudo.pdf"
    )
    assert [r.loinc for r in extracted.rows] == [
        "4548-4",
        "2345-7",
        "718-7",
        "4544-3",
        "2093-3",
        "2085-9",
        "2160-0",
        "3016-3",
        "3024-7",
    ]
    assert all(not row.confirmed for row in extracted.rows)


@POPPLER
@pytest.mark.parametrize(
    ("lines", "message", "loincs"),
    [
        (
            [HEADER, "HbA1c (Hemoglobina glicada) 5,4 % 4,0-5,6", "Ferritin 12 ng/mL 20-200"],
            None,
            ["2276-4"],
        ),
        ([HEADER, "2345-7 90 mg/dL 70–99", "2498-4 75 µg/dL 50-170"], None, ["2345-7", "2498-4"]),
        ([HEADER, "Glicose....: 92 mg/dL"], None, ["2345-7"]),
        ([HEADER, "2345-7 Glucose 90 mg/dL"], NAMES_REFUSED_MESSAGE, []),
        ([HEADER, "Leucócitos 6.500 /mm³"], NAMES_REFUSED_MESSAGE, []),
        (["Hemoglobin (Ferritin) 2276-4 12 ng/mL"], NAMES_REFUSED_MESSAGE, []),
        ([HEADER, "Bilirrubina total 0,8 mg/dL"], NO_ROWS_MESSAGE, []),
        (
            [HEADER, "Ácido úrico 5,2 mg/dL 3,5 a 7,2", "CREATINOQUINASE TOTAL (CK) 120 U/L"],
            None,
            ["3084-1", "2157-6"],
        ),
    ],
)
def test_review_pdfs(lines, message, loincs):
    extracted = extract_document(latin1_pdf(lines), "report.pdf")
    assert [row.loinc for row in extracted.rows] == loincs
    shown = [w for w in extracted.warnings if w in (NO_ROWS_MESSAGE, NAMES_REFUSED_MESSAGE)]
    assert shown == ([message] if message else [])
    if "Ferritin" in lines[0]:
        assert any("conflicting" in w for w in extracted.warnings)


@POPPLER
def test_glucose_with_bracketed_local_name_gives_no_row():
    for name in ("Glicose", "Glucosa", "Glukose", "Glycémie"):
        extracted = extract_document(
            latin1_pdf([HEADER, f"Glucose ({name}) 2 h mg/dL 70-99"]), "report.pdf"
        )
        assert extracted.rows == []
        assert extracted.warnings[0] == NAMES_REFUSED_MESSAGE


def scanned_pdf(tmp_path, image_lines: list[str], text_layer: str = "") -> bytes:
    source = tmp_path / "image.pdf"
    source.write_bytes(text_pdf(image_lines))
    prefix = tmp_path / "scan"
    subprocess.run(
        ["pdftoppm", "-singlefile", "-scale-to", "1800", str(source), str(prefix)],
        check=True,
        capture_output=True,
        timeout=20,
    )
    _, dimensions, _, pixels = prefix.with_suffix(".ppm").read_bytes().split(b"\n", 3)
    width, height = dimensions.split()
    compressed = zlib.compress(pixels)
    draw = b"q 612 0 0 792 0 0 cm /Im1 Do Q"
    if text_layer:
        draw += b" BT /F1 6 Tf 20 20 Td (" + text_layer.encode() + b") Tj ET"
    return pdf_bytes(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /XObject << /Im1 4 0 R >> /Font << /F1 6 0 R >> >> "
            b"/Contents 5 0 R >>",
            b"<< /Type /XObject /Subtype /Image /Width "
            + width
            + b" /Height "
            + height
            + b" /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /FlateDecode /Length "
            + str(len(compressed)).encode()
            + b" >>\nstream\n"
            + compressed
            + b"\nendstream",
            f"<< /Length {len(draw)} >>\nstream\n".encode() + draw + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        ]
    )


@OCR_TOOLS
def test_scan_with_partial_text_layer_still_uses_ocr(tmp_path):
    extracted = extract_document(
        scanned_pdf(
            tmp_path,
            [HEADER, "Ferritin 12 ng/mL 20-200", "TSH 2.1 mIU/L"],
            text_layer="Ferritin",
        ),
        "scan.pdf",
    )
    assert extracted.pages[0].method == "ocr"
    assert [(r.loinc, r.value) for r in extracted.rows] == [("2276-4", "12"), ("3016-3", "2.1")]


@OCR_TOOLS
@pytest.mark.parametrize(
    "line",
    ["Glicose 2 h mg/dL 70 a 99", "Glucosa 2 h mg/dL 70 a 99", "Glukose 2 h mg/dL 70 bis 99"],
)
def test_scanned_qualifier_line_gives_no_row(tmp_path, line):
    extracted = extract_document(scanned_pdf(tmp_path, [HEADER, line]), "scan.pdf")
    assert extracted.pages[0].method == "ocr"
    assert extracted.rows == []


@OCR_TOOLS
def test_scanned_local_line_drafts(tmp_path):
    extracted = extract_document(
        scanned_pdf(tmp_path, [HEADER, "Glicose 92 mg/dL 70 a 99"]), "scan.pdf"
    )
    assert extracted.pages[0].method == "ocr"
    assert [(r.loinc, r.value, r.reference_low, r.reference_high) for r in extracted.rows] == [
        ("2345-7", "92", "70", "99")
    ]


@POPPLER
def test_flag_lines_from_a_text_pdf():
    lines = [line for line, _ in FLAG_LINES]
    extracted = extract_document(text_pdf([HEADER, *lines]), "report.pdf")
    assert extracted.pages[0].method == "text"
    assert table(extracted) == [row for _, row in FLAG_LINES]


@OCR_TOOLS
def test_flag_lines_from_a_scan(tmp_path):
    lines = [line for line, _ in FLAG_LINES[:6]]
    extracted = extract_document(scanned_pdf(tmp_path, [HEADER, *lines]), "scan.pdf")
    assert extracted.pages[0].method == "ocr"
    assert table(extracted) == [row for _, row in FLAG_LINES[:6]]


@pytest.mark.parametrize(
    ("line", "row"),
    [
        ("CRP 0.8 mg/L < 5.0", ("1988-5", "0.8", "mg/L", "", "5.0")),
        ("CRP 0.8 mg/L <5", ("1988-5", "0.8", "mg/L", "", "5")),
        ("CRP 9.1 H mg/L <= 5.0", ("1988-5", "9.1", "mg/L", "", "5.0")),
        ("CRP 9.1 mg/L ≤5.0 mg/L H", ("1988-5", "9.1", "mg/L", "", "5.0")),
        ("HDL cholesterol 52 mg/dL > 40", ("2085-9", "52", "mg/dL", "40", "")),
        ("HDL cholesterol 38 mg/dL ≥40 (L)", ("2085-9", "38", "mg/dL", "40", "")),
        ("LDL cholesterol 118 mg/dL <130", ("13457-7", "118", "mg/dL", "", "130")),
    ],
)
def test_a_one_sided_lab_range_keeps_its_row(monkeypatch, line, row):
    assert found(monkeypatch, [line]) == [row]


@pytest.mark.parametrize(
    "line",
    [
        "CRP 0.8 mg/L <",
        "CRP 0.8 mg/L < 5.0 see note",
        "CRP 0.8 mg/L < 5.0 mg/dL",
        "CRP 0.8 mg/L < 5.0 < 10.0",
        "CRP 0.8 mg/L 1-3 < 5.0",
        "CRP 0.8 mg/L < -5.0",
        "Ferritin 12 ng/mL < 1,250",
        "Glucose 90 mg/dL (<100)",
        "Glucose 90 mg/dL 5.0",
    ],
)
def test_an_unclear_one_sided_range_still_gives_no_row(monkeypatch, line):
    assert found(monkeypatch, [line]) == []
