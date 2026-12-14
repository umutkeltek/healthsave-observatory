"""Lab report names in pt-BR, es, de and fr. Made-up values; no patient data."""

import shutil
import subprocess
import zlib
from collections import defaultdict

import pytest
from contracts.lab_imports import LabDocumentPage
from normalization import lab_documents
from normalization.lab_documents import (
    NAMES_REFUSED_MESSAGE,
    NO_ROWS_MESSAGE,
    draft_rows,
    extract_document,
)
from normalization.labs import MARKER_CATALOG

from tests.test_lab_document_review import pdf_bytes, text_pdf


def rows_for(lines: list[str]):
    return draft_rows([LabDocumentPage(page=1, text="\n".join(lines), method="text")]).rows


def found(lines: list[str]):
    return [(r.loinc, r.value, r.unit, r.reference_low, r.reference_high) for r in rows_for(lines)]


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


def test_portuguese_report_names():
    assert found(PT_BR) == [
        ("4548-4", "5,4", "%", "4,0", "5,6"),
        ("2345-7", "92", "mg/dL", "70", "99"),
        ("718-7", "14,1", "g/dL", "13,5", "17,5"),
        ("4544-3", "42,0", "%", "39,0", "50,0"),
        ("2093-3", "180", "mg/dL", "", ""),
        ("2085-9", "55", "mg/dL", "", ""),
        ("13457-7", "100", "mg/dL", "", ""),
        ("2160-0", "0,90", "mg/dL", "0,70", "1,30"),
        ("3016-3", "2,10", "µUI/mL", "0,45", "4,50"),
        ("3024-7", "1,20", "ng/dL", "0,70", "1,80"),
    ]


def test_german_report_names():
    lines = [
        "Hämoglobin 14,2 g/dl 13,5 bis 17,5",
        "Leukozyten 6,8 /nl 4,0 - 10,0",
        "Thrombozyten 250 Tsd/µl 150 - 400",
        "Gesamtcholesterin 190 mg/dl",
        "Kreatinin 0,9 mg/dl 0,7 bis 1,2",
        "GPT (ALT) 22 U/l 10 - 50",
        "Freies T4 1,3 ng/dl 0,9 - 1,7",
    ]
    assert [row[0] for row in found(lines)] == [
        "718-7",
        "6690-2",
        "777-3",
        "2093-3",
        "2160-0",
        "1742-6",
        "3024-7",
    ]
    assert found(lines)[0][3:] == ("13,5", "17,5")


def test_spanish_report_names():
    lines = [
        "Hemoglobina glicosilada 5,3 % 4,0 a 5,6",
        "Glucosa 88 mg/dL 70 - 110",
        "Colesterol HDL 52 mg/dL",
        "Triglicéridos 110 mg/dL 0 a 150",
        "Plaquetas 230 10^3/µL 150 a 450",
        "Hierro 90 µg/dL 60 a 170",
    ]
    assert [row[0] for row in found(lines)] == [
        "4548-4",
        "2345-7",
        "2085-9",
        "2571-8",
        "777-3",
        "2498-4",
    ]


def test_french_report_names():
    lines = [
        "Hémoglobine 13,8 g/dL 12,0 à 16,0",
        "Glycémie 0,95 g/L 0,70 à 1,10",
        "Cholestérol LDL calculé 1,10 g/L",
        "Créatinine 8,5 mg/L 6,0 à 12,0",
        "Ferritine 85 µg/L 20 à 250",
        "ASAT 24 UI/L 5 à 40",
    ]
    assert found(lines) == [
        ("718-7", "13,8", "g/dL", "12,0", "16,0"),
        ("2345-7", "0,95", "g/L", "0,70", "1,10"),
        ("13457-7", "1,10", "g/L", "", ""),
        ("2160-0", "8,5", "mg/L", "6,0", "12,0"),
        ("2276-4", "85", "µg/L", "20", "250"),
        ("1920-8", "24", "UI/L", "5", "40"),
    ]


def test_near_neighbours_give_no_row():
    assert (
        found(
            [
                "ÁCIDO ÚRICO 5,2 mg/dL 3,5 a 7,2",
                "CREATINOQUINASE TOTAL (CK) 120 U/L 30 a 200",
                "CK TOTAL 120 U/L",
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
            ]
        )
        == []
    )


def test_unit_chooses_between_mass_and_molar_codes():
    assert [row[0] for row in found(["Glicose 5,1 mmol/L", "Hemoglobina glicada 37 mmol/mol"])] == [
        "14749-6",
        "59261-8",
    ]


def test_layout_prefixes_and_printed_codes():
    assert [row[0] for row in found(["• TGO (AST) 22 U/L 5 a 40", "2. Glicose: 90 mg/dL"])] == [
        "1920-8",
        "2345-7",
    ]
    assert found(["Glicose 2345-7 90 mg/dL 70 a 99"]) == []
    assert found(["2345-7 Glucose 90 mg/dL"]) == []
    assert found(["Hemoglobina 2276-4 12 ng/mL"]) == []


def test_english_results_unchanged():
    assert found(
        [
            "Hemoglobin 13.9 g/dL 13.0-17.0",
            "HbA1c 5.4 % 4.0-5.6",
            "Total cholesterol 190 mg/dL",
            "LDL cholesterol 110 mg/dL 0-130",
            "TSH 2.1 mIU/L 0.4-4.0",
            "25-OH Vitamin D 32 ng/mL 30-100",
            "Ferritin <=12 ng/mL 20-200",
            "Glucose 14749-6 5.2 mmol/L 3.9-5.6",
            "Ferritin 12 H ng/mL 20-200",
        ]
    ) == [
        ("718-7", "13.9", "g/dL", "13.0", "17.0"),
        ("4548-4", "5.4", "%", "4.0", "5.6"),
        ("2093-3", "190", "mg/dL", "", ""),
        ("13457-7", "110", "mg/dL", "0", "130"),
        ("3016-3", "2.1", "mIU/L", "0.4", "4.0"),
        ("1989-3", "32", "ng/mL", "30", "100"),
        ("2276-4", "<=12", "ng/mL", "20", "200"),
        ("14749-6", "5.2", "mmol/L", "3.9", "5.6"),
        ("2276-4", "12", "ng/mL", "20", "200"),
    ]


def test_alias_table_names_only_catalog_markers_once():
    codes = defaultdict(set)
    for loinc, names in lab_documents._LOCALIZED_NAMES.items():
        assert loinc in MARKER_CATALOG
        for name in names:
            codes[lab_documents._fold(name)[0]].add(loinc)
    for name, loinc in lab_documents._ENGLISH_ALIASES.items():
        codes[name].add(loinc)
    assert {name: c for name, c in codes.items() if len(c) > 1} == {}


def latin1_pdf(lines: list[str]) -> bytes:
    stream = (
        b"BT /F1 14 Tf 40 740 Td "
        + b" 0 -24 Td ".join(b"(" + line.encode("latin-1") + b") Tj" for line in lines)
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


@pytest.mark.skipif(not shutil.which("pdftotext"), reason="local Poppler required")
def test_portuguese_pdf_reads_accented_names():
    extracted = extract_document(
        latin1_pdf(["Laudo sintético - não é de um paciente"] + PT_BR[:8]), "laudo.pdf"
    )
    assert len(extracted.rows) == 8
    assert NO_ROWS_MESSAGE not in extracted.warnings
    assert all(not row.confirmed for row in extracted.rows)


@pytest.mark.skipif(not shutil.which("pdftotext"), reason="local Poppler required")
def test_pdf_without_known_names_explains_why():
    extracted = extract_document(
        latin1_pdf(["Synthetic report - not a patient", "Ácido úrico 5,2 mg/dL 3,5 a 7,2"]),
        "unknown.pdf",
    )
    assert extracted.rows == []
    assert extracted.warnings[0] == NO_ROWS_MESSAGE
    assert NO_ROWS_MESSAGE == (
        "No test names were recognised. This reader knows common test names in English, "
        "Portuguese, Spanish, German and French, and printed LOINC codes; add results with "
        "Add a result."
    )


ROUND_TWO_REFUSED = [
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
]


@pytest.mark.parametrize("line", ROUND_TWO_REFUSED)
def test_unsure_lines_give_no_row(line):
    assert found([line]) == []


def test_named_conflicts_are_reported_not_drafted():
    drafted = draft_rows(
        [LabDocumentPage(page=1, text="Hemoglobin (Ferritin) 2276-4 12 ng/mL", method="text")]
    )
    assert drafted.rows == [] and drafted.conflicts == ["Page 1, line 1"]


def test_known_qualifiers_and_count_units_still_draft():
    assert found(
        [
            "Colesterol LDL (Friedewald) 100 mg/dL",
            "LDL-Cholesterin berechnet 102 mg/dl",
            "Hemoglobin (HGB) 14 g/dL",
            "Leucócitos 6500 /mm³ 4000 a 11000",
            "Hémoglobine 13,8 g/dL",
            "25-OH Vitamina D3 30 ng/mL",
        ]
    ) == [
        ("13457-7", "100", "mg/dL", "", ""),
        ("13457-7", "102", "mg/dl", "", ""),
        ("718-7", "14", "g/dL", "", ""),
        ("6690-2", "6500", "/mm³", "4000", "11000"),
        ("718-7", "13,8", "g/dL", "", ""),
        ("1989-3", "30", "ng/mL", "", ""),
    ]


@pytest.mark.skipif(not shutil.which("pdftotext"), reason="local Poppler required")
def test_pdf_with_names_but_unsafe_values_says_so():
    extracted = extract_document(
        latin1_pdf(["Synthetic report - not a patient", "Leucócitos 6.500 /mm³"]), "refused.pdf"
    )
    assert extracted.rows == []
    assert extracted.warnings[0] == NAMES_REFUSED_MESSAGE
    assert NO_ROWS_MESSAGE not in extracted.warnings


ROUND_THREE_REFUSED = [
    "Creatinina 80 mg/dL (urina 24h)",
    "Glicose 140 mg/dL (pós-prandial)",
    "HbA1c (Hemoglobina glicada) 4 a 6 %",
    "Hemoglobin (HGB) 13 to 17 g/dL",
    "Hemoglobina 14 g/dL 120 a 160 g/L",
    "Leucócitos 6500 /mm³ 0 a 11 000,0",
    "Leucócitos 6.500 /mm³",
    "Glicose 92 mg/dL 70 a 99 jejum",
    "Glicose 92 a 99 mg/dL",
]


@pytest.mark.parametrize("line", ROUND_THREE_REFUSED)
def test_strict_line_shape_refuses_everything_else(line):
    drafted = draft_rows([LabDocumentPage(page=1, text=line, method="text")])
    assert drafted.rows == []
    assert drafted.refused or drafted.conflicts


def test_reference_unit_must_match_value_unit():
    assert found(["Hemoglobina 14 g/dL 12 a 16 g/dL"]) == [("718-7", "14", "g/dL", "12", "16")]


def test_english_decimal_point_is_kept():
    assert found(["TSH 1.234 mIU/L", "Creatinine 1.250 mg/dL"]) == [
        ("3016-3", "1.234", "mIU/L", "", ""),
        ("2160-0", "1.250", "mg/dL", "", ""),
    ]
    assert found(["1. Ferritin 12 ng/mL", "Ferritin ....: 12 ng/mL"]) == []


OCR_TOOLS = pytest.mark.skipif(
    not all(shutil.which(tool) for tool in ("pdftotext", "pdftoppm", "tesseract")),
    reason="local PDF and OCR tools required",
)


@OCR_TOOLS
@pytest.mark.parametrize(
    ("lines", "message", "loincs"),
    [
        (
            ["Synthetic report - not a patient", "Leucócitos 6.500 /mm³"],
            NAMES_REFUSED_MESSAGE,
            [],
        ),
        (["Hemoglobin (Ferritin) 2276-4 12 ng/mL"], NAMES_REFUSED_MESSAGE, []),
        (["Synthetic report - not a patient", "Glicose 92 mg/dL"], None, ["2345-7"]),
        (["Ácido úrico 5,2 mg/dL"], NO_ROWS_MESSAGE, []),
    ],
)
def test_pdf_messages_are_exclusive(lines, message, loincs):
    extracted = extract_document(latin1_pdf(lines), "report.pdf")
    assert [row.loinc for row in extracted.rows] == loincs
    shown = [w for w in extracted.warnings if w in (NO_ROWS_MESSAGE, NAMES_REFUSED_MESSAGE)]
    assert shown == ([message] if message else [])
    if "Ferritin" in lines[0]:
        assert any("conflicting" in w for w in extracted.warnings)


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
            ["Synthetic report - not a patient", "Ferritin 12 ng/mL 20-200", "TSH 2.1 mIU/L"],
            text_layer="Ferritin",
        ),
        "scan.pdf",
    )
    assert extracted.pages[0].method == "ocr"
    assert [(r.loinc, r.value) for r in extracted.rows] == [("2276-4", "12"), ("3016-3", "2.1")]


@OCR_TOOLS
@pytest.mark.parametrize(
    ("line", "language"),
    [
        ("Glicose 2 h mg/dL 70 a 99", "pt"),
        ("Glucosa 2 h mg/dL 70 a 99", "es"),
        ("Glukose 2 h mg/dL 70 bis 99", "de"),
    ],
)
def test_scanned_qualifier_line_gives_no_row(tmp_path, line, language):
    extracted = extract_document(
        scanned_pdf(tmp_path, ["Synthetic report - not a patient", line]), f"{language}.pdf"
    )
    assert extracted.pages[0].method == "ocr"
    assert extracted.rows == []


@OCR_TOOLS
def test_short_text_page_goes_to_ocr_as_on_main():
    extracted = extract_document(latin1_pdf(["1. TSH 1.234 mIU/L"]), "short.pdf")
    assert extracted.pages[0].method == "ocr"


ROUND_FOUR_REFUSED = [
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
]


@pytest.mark.parametrize("line", ROUND_FOUR_REFUSED)
def test_non_english_value_must_follow_the_name(line):
    drafted = draft_rows([LabDocumentPage(page=1, text=line, method="text")])
    assert drafted.rows == []
    assert drafted.refused or drafted.conflicts


@pytest.mark.parametrize(
    "line",
    ["Glucosa (ayunas) 2345-7 90 mg/dL", "Serum [x] 2345-7 90 mg/dL", "Glykämie 2345-7 90 mg/dL"],
)
def test_printed_code_fallback_needs_a_plain_line(line):
    drafted = draft_rows([LabDocumentPage(page=1, text=line, method="text")])
    assert drafted.rows == [] and drafted.refused


def test_english_round_four_results():
    assert found(
        ["2345-7 90 mg/dL", "HGB (Hemoglobin) 139 g/L", "Vitamin B12 432 pg/mL 180-1,200"]
    ) == [
        ("2345-7", "90", "mg/dL", "", ""),
        ("718-7", "139", "g/L", "", ""),
        ("2132-9", "432", "pg/mL", "180", "1,200"),
    ]
