from io import BytesIO
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import tempfile
from xml.etree import ElementTree
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

import iris_kg


def create_docx(text: str) -> bytes:
    namespace = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    ElementTree.register_namespace("w", namespace)

    def tag(local_name):
        return f"{{{namespace}}}{local_name}"

    document = ElementTree.Element(tag("document"))
    body = ElementTree.SubElement(document, tag("body"))
    heading = ElementTree.SubElement(body, tag("p"))
    properties = ElementTree.SubElement(heading, tag("pPr"))
    style = ElementTree.SubElement(properties, tag("pStyle"))
    style.set(tag("val"), "Heading1")

    def add_text_to_paragraph(paragraph, value):
        run = ElementTree.SubElement(paragraph, tag("r"))
        text_element = ElementTree.SubElement(run, tag("t"))
        text_element.text = value

    add_text_to_paragraph(heading, "Policy")
    body_paragraph = ElementTree.SubElement(body, tag("p"))
    add_text_to_paragraph(body_paragraph, text)
    table = ElementTree.SubElement(body, tag("tbl"))
    row = ElementTree.SubElement(table, tag("tr"))
    for value in ("Owner", "Finance"):
        cell = ElementTree.SubElement(row, tag("tc"))
        cell_paragraph = ElementTree.SubElement(cell, tag("p"))
        add_text_to_paragraph(cell_paragraph, value)

    buffer = BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as package:
        package.writestr(
            "[Content_Types].xml",
            b"""<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
            <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
            <Default Extension="xml" ContentType="application/xml"/>
            <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
            </Types>""",
        )
        package.writestr(
            "_rels/.rels",
            b"""<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
            <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
            </Relationships>""",
        )
        package.writestr(
            "word/document.xml",
            ElementTree.tostring(document, encoding="utf-8", xml_declaration=True),
        )
    return buffer.getvalue()


def test_connection_can_be_used_from_another_thread():
    with tempfile.TemporaryDirectory() as tmp:
        conn = iris_kg.connect(Path(tmp) / "test.db")
        try:
            with ThreadPoolExecutor(max_workers=1) as executor:
                result = executor.submit(
                    lambda: conn.execute("SELECT 1").fetchone()[0]
                ).result()
            assert result == 1
        finally:
            conn.close()


def test_docx_upload_replaces_seed_and_keeps_passage_citations():
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "test.db"
        iris_kg.ingest(db)
        prepared = iris_kg.prepare_docx_documents(
            [
                ("Policy.docx", create_docx("Invoice retention is seven years.")),
                ("Operations.docx", create_docx("The finance team reviews invoices.")),
            ]
        )

        result = iris_kg.ingest_uploaded_docx(prepared, db)
        conn = iris_kg.connect(db)
        try:
            assert result["documents"] == 2
            assert conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 2
            assert conn.execute(
                "SELECT COUNT(*) FROM relationships WHERE type='CONTAINS'"
            ).fetchone()[0] >= 2
            answer = iris_kg.grounded_answer(conn, "invoice retention period")
            assert answer["evidence"]
            assert answer["evidence"][0]["document"] == "Policy"
            document_ids = {
                row["name"]: row["id"]
                for row in conn.execute("SELECT id, name FROM documents")
            }
            policy_passages = iris_kg.document_passages(
                conn, document_ids["Policy"]
            )
            operations_passages = iris_kg.document_passages(
                conn, document_ids["Operations"]
            )
            assert policy_passages and operations_passages
            assert any(
                "Invoice retention" in row["text"] for row in policy_passages
            )
            assert any(
                "finance team reviews invoices" in row["text"]
                for row in operations_passages
            )
            onboarding = iris_kg.onboarding(conn, "PMO lead", "Experienced")
            assert len(onboarding) == 2
            assert all(
                conn.execute(
                    "SELECT 1 FROM passages WHERE id=?", (item["passage_id"],)
                ).fetchone()
                for item in onboarding
            )
        finally:
            conn.close()


def test_traceability_changes_with_selected_obligation():
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "test.db"
        iris_kg.ingest(db)
        conn = iris_kg.connect(db)
        try:
            onboarding = iris_kg.trace_relationships(
                conn, "obligation-data-onboarding"
            )
            reconciliation = iris_kg.trace_relationships(
                conn, "obligation-reconciliation"
            )
            reporting = iris_kg.trace_relationships(conn, "obligation-reporting")

            assert onboarding and reconciliation and reporting
            assert [dict(row) for row in onboarding] != [
                dict(row) for row in reconciliation
            ]
            assert any(row["connected_entity"] == "PMO Lead" for row in reporting)
            assert all(row["document"] for row in onboarding + reconciliation + reporting)
        finally:
            conn.close()


def test_invalid_docx_is_rejected_before_corpus_replacement():
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "test.db"
        iris_kg.ingest(db)
        with pytest.raises(ValueError, match="valid DOCX"):
            iris_kg.prepare_docx_documents([("broken.docx", b"not a DOCX")])

        conn = iris_kg.connect(db)
        try:
            assert conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 3
        finally:
            conn.close()


def test_seeded_graph_meets_minimum_size():
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "test.db"
        result = iris_kg.ingest(db)
        assert result["documents"] == 3
        assert result["entities"] >= 20
        assert result["relationships"] >= 30
        assert result["passages"] >= 3


def test_grounded_answer_cites_evidence():
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "test.db"
        iris_kg.ingest(db)
        conn = iris_kg.connect(db)
        result = iris_kg.grounded_answer(
            conn, "Which documents define data onboarding responsibilities?"
        )
        assert "document" in result["answer"].lower()
        assert result["evidence"]
        assert all(item["document"] for item in result["evidence"])
        conn.close()


def test_low_confidence_items_are_reviewable():
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "test.db"
        iris_kg.ingest(db)
        conn = iris_kg.connect(db)
        review = conn.execute(
            "SELECT COUNT(*) FROM relationships WHERE status='needs_review'"
        ).fetchone()[0]
        assert review >= 2
        conflicts = iris_kg.conflicts(conn)
        assert any(item["status"] == "needs_review" for item in conflicts)
        conn.close()
