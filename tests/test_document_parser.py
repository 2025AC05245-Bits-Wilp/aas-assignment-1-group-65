import pytest

from docx import Document

from src.document_parser import parse_file


def test_json_parsing(tmp_path):
    source = tmp_path / "sample.json"

    source.write_text('{"employee_id": "E001"}')

    result = parse_file(source)

    assert result["content_type"] == "structured"
    assert result["content"]["employee_id"] == "E001"


def test_text_parsing(tmp_path):
    source = tmp_path / "sample.txt"

    source.write_text("Python programming")

    result = parse_file(source)

    assert result["content_type"] == "unstructured"
    assert result["content"] == "Python programming"


def test_csv_parsing(tmp_path):
    source = tmp_path / "sample.csv"

    source.write_text("employee_id,skill\nE001,React\n")

    result = parse_file(source)

    assert result["content"][0]["skill"] == "React"


def test_docx_parsing(tmp_path):
    source = tmp_path / "sample.docx"

    document = Document()

    document.add_paragraph("Internal CI/CD deployment")

    document.save(source)

    result = parse_file(source)

    assert "Internal CI/CD" in result["content"]


def test_invalid_json(tmp_path):
    source = tmp_path / "invalid.json"

    source.write_text("{invalid json")

    with pytest.raises(ValueError):
        parse_file(source)


def test_pdf_parsing(tmp_path):
    from reportlab.pdfgen import canvas

    source = tmp_path / "sample.pdf"

    pdf = canvas.Canvas(str(source))

    pdf.drawString(100, 700, "Python and FastAPI training")

    pdf.save()

    result = parse_file(source)

    assert "Python and FastAPI" in result["content"]
