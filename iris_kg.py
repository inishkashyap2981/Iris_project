import hashlib
import io
import json
import os
import sqlite3
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile
from typing import Iterable

ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "iris.db"
MAX_DOCX_FILE_SIZE = 20 * 1024 * 1024
MAX_DOCX_BATCH_SIZE = 50 * 1024 * 1024
MAX_DOCX_FILES = 20


def connect(db_path: Path = DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(db_path: Path = DB_PATH) -> sqlite3.Connection:
    conn = connect(db_path)
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS documents (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, version TEXT NOT NULL,
            document_type TEXT, authoritative INTEGER NOT NULL DEFAULT 0,
            modified_date TEXT, sha256 TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS passages (
            id TEXT PRIMARY KEY, document_id TEXT NOT NULL, section TEXT NOT NULL,
            location TEXT NOT NULL, text TEXT NOT NULL, version TEXT NOT NULL,
            FOREIGN KEY(document_id) REFERENCES documents(id)
        );
        CREATE TABLE IF NOT EXISTS entities (
            id TEXT PRIMARY KEY, type TEXT NOT NULL, name TEXT NOT NULL,
            properties TEXT NOT NULL DEFAULT '{}', confidence REAL NOT NULL,
            status TEXT NOT NULL DEFAULT 'approved', evidence_id TEXT,
            created_at TEXT, modified_at TEXT,
            FOREIGN KEY(evidence_id) REFERENCES passages(id)
        );
        CREATE TABLE IF NOT EXISTS relationships (
            id TEXT PRIMARY KEY, source_id TEXT NOT NULL, target_id TEXT NOT NULL,
            type TEXT NOT NULL, properties TEXT NOT NULL DEFAULT '{}',
            confidence REAL NOT NULL, status TEXT NOT NULL DEFAULT 'approved',
            evidence_id TEXT NOT NULL,
            FOREIGN KEY(source_id) REFERENCES entities(id),
            FOREIGN KEY(target_id) REFERENCES entities(id),
            FOREIGN KEY(evidence_id) REFERENCES passages(id)
        );
        CREATE TABLE IF NOT EXISTS ingestion_runs (
            id TEXT PRIMARY KEY, document_id TEXT NOT NULL, status TEXT NOT NULL,
            started_at TEXT NOT NULL, completed_at TEXT, message TEXT,
            FOREIGN KEY(document_id) REFERENCES documents(id)
        );
        CREATE TABLE IF NOT EXISTS audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT, action TEXT NOT NULL,
            object_id TEXT, details TEXT, created_at TEXT NOT NULL
        );
        """
    )
    conn.commit()
    return conn


def reset_db(db_path: Path = DB_PATH) -> sqlite3.Connection:
    if db_path.exists():
        db_path.unlink()
    return init_db(db_path)


DOCUMENTS = [
    {
        "id": "doc-contract-v3",
        "name": "IRIS Contractual Schedule V3",
        "version": "3.0",
        "document_type": "Contract schedule",
        "authoritative": 1,
        "modified_date": "2026-08-14",
        "file": "data/contract_schedule.md",
    },
    {
        "id": "doc-solution-v2",
        "name": "IRIS Solution Overview V2",
        "version": "2.0",
        "document_type": "Solution design",
        "authoritative": 1,
        "modified_date": "2026-09-03",
        "file": "data/solution_overview.md",
    },
    {
        "id": "doc-pmo-v4",
        "name": "IRIS Delivery and Governance Plan V4",
        "version": "4.0",
        "document_type": "Delivery plan",
        "authoritative": 1,
        "modified_date": "2026-09-10",
        "file": "data/delivery_plan.md",
    },
]


PASSAGES = [
    ("ps-contract-1", "doc-contract-v3", "4. Data Responsibilities", "Section 4.1", "The Supplier shall onboard governed finance data products to the IRIS Data Platform by 30 September 2026."),
    ("ps-contract-2", "doc-contract-v3", "4. Data Responsibilities", "Section 4.2", "The supplier is responsible for reconciliation controls and for notifying the Data Owner of unresolved breaks."),
    ("ps-contract-3", "doc-contract-v3", "6. Reporting", "Section 6.1", "Monthly delivery status and control evidence shall be submitted to the PMO Lead."),
    ("ps-contract-4", "doc-contract-v3", "9. Dependencies", "Section 9.2", "SAP Finance access is a dependency for production cutover."),
    ("ps-solution-1", "doc-solution-v2", "2. Architecture", "Section 2.1", "The Data Onboarding Service validates, transforms and publishes governed data products to the IRIS Data Platform."),
    ("ps-solution-2", "doc-solution-v2", "3. Data Flows", "Section 3.2", "SAP Finance feeds source records through the governed ingestion pipeline and reconciliation control."),
    ("ps-solution-3", "doc-solution-v2", "5. Agent Platform", "Section 5.1", "The Enterprise Agent Platform may retrieve approved knowledge graph evidence for assistant responses."),
    ("ps-solution-4", "doc-solution-v2", "7. Security", "Section 7.3", "Secrets are stored in Key Vault and access follows least-privilege Entra ID roles."),
    ("ps-pmo-1", "doc-pmo-v4", "3. Workstreams", "Section 3.1", "Data Onboarding owns the Data Product Catalogue, ingestion pipelines and the reconciliation deliverable."),
    ("ps-pmo-2", "doc-pmo-v4", "5. Milestones", "Section 5.2", "The data production cutover milestone is 30 September 2026."),
    ("ps-pmo-3", "doc-pmo-v4", "5. Milestones", "Section 5.3", "The onboarding readiness review depends on completion of the Data Onboarding Pack."),
    ("ps-pmo-4", "doc-pmo-v4", "7. Ownership", "Section 7.1", "The Data Engineering Lead owns ingestion delivery; the PMO Lead owns delivery reporting."),
]


ENTITIES = [
    ("doc-contract-v3", "Document", "IRIS Contractual Schedule V3", 1.0, "approved", "ps-contract-1"),
    ("doc-solution-v2", "Document", "IRIS Solution Overview V2", 1.0, "approved", "ps-solution-1"),
    ("doc-pmo-v4", "Document", "IRIS Delivery and Governance Plan V4", 1.0, "approved", "ps-pmo-1"),
    ("sect-contract-4", "Section", "Contract Section 4 - Data Responsibilities", 1.0, "approved", "ps-contract-1"),
    ("sect-solution-2", "Section", "Solution Section 2 - Architecture", 1.0, "approved", "ps-solution-1"),
    ("sect-pmo-3", "Section", "Plan Section 3 - Workstreams", 1.0, "approved", "ps-pmo-1"),
    ("obligation-data-onboarding", "Obligation", "Data onboarding obligation", 1.0, "approved", "ps-contract-1"),
    ("obligation-reconciliation", "Obligation", "Reconciliation and notification obligation", 0.98, "approved", "ps-contract-2"),
    ("obligation-reporting", "Obligation", "Monthly delivery status reporting", 0.97, "approved", "ps-contract-3"),
    ("requirement-cutover", "Requirement", "Production cutover readiness", 0.96, "approved", "ps-contract-4"),
    ("requirement-governance", "Requirement", "Governed data product onboarding", 0.95, "approved", "ps-solution-1"),
    ("process-finance", "BusinessProcess", "SAP Finance data onboarding", 0.96, "approved", "ps-solution-2"),
    ("workstream-data", "Workstream", "Data Onboarding Workstream", 1.0, "approved", "ps-pmo-1"),
    ("workstream-pmo", "Workstream", "PMO and Governance", 0.99, "approved", "ps-pmo-4"),
    ("component-ingestion", "SolutionComponent", "Data Onboarding Service", 0.99, "approved", "ps-solution-1"),
    ("component-agent", "SolutionComponent", "Enterprise Agent Platform", 0.96, "approved", "ps-solution-3"),
    ("component-keyvault", "SolutionComponent", "Azure Key Vault", 0.98, "approved", "ps-solution-4"),
    ("deliverable-catalogue", "Deliverable", "Data Product Catalogue", 0.97, "approved", "ps-pmo-1"),
    ("deliverable-pipeline", "Deliverable", "Governed Ingestion Pipeline", 0.99, "approved", "ps-pmo-1"),
    ("deliverable-reconciliation", "Deliverable", "Reconciliation Deliverable", 0.98, "approved", "ps-pmo-1"),
    ("deliverable-pack", "Deliverable", "Data Onboarding Pack", 0.94, "approved", "ps-pmo-3"),
    ("milestone-cutover", "Milestone", "Data Production Cutover", 1.0, "approved", "ps-pmo-2"),
    ("milestone-readiness", "Milestone", "Onboarding Readiness Review", 0.95, "approved", "ps-pmo-3"),
    ("dependency-sap", "Dependency", "SAP Finance access", 0.99, "approved", "ps-contract-4"),
    ("owner-data-lead", "Owner", "Data Engineering Lead", 1.0, "approved", "ps-pmo-4"),
    ("owner-pmo", "Owner", "PMO Lead", 1.0, "approved", "ps-pmo-4"),
    ("owner-data-owner", "Owner", "Data Owner", 0.98, "approved", "ps-contract-2"),
    ("risk-breaks", "Risk", "Unresolved reconciliation breaks", 0.88, "approved", "ps-contract-2"),
    ("control-reconcile", "Control", "Reconciliation control", 0.97, "approved", "ps-solution-2"),
    ("decision-authority", "Decision", "Contract V3 defines cutover obligation", 0.84, "needs_review", "ps-contract-1"),
]


RELATIONS = [
    ("doc-contract-v3", "sect-contract-4", "CONTAINS", 1.0, "approved", "ps-contract-1"),
    ("doc-solution-v2", "sect-solution-2", "CONTAINS", 1.0, "approved", "ps-solution-1"),
    ("doc-pmo-v4", "sect-pmo-3", "CONTAINS", 1.0, "approved", "ps-pmo-1"),
    ("sect-contract-4", "obligation-data-onboarding", "STATES", 1.0, "approved", "ps-contract-1"),
    ("sect-contract-4", "obligation-reconciliation", "STATES", 0.98, "approved", "ps-contract-2"),
    ("sect-contract-4", "obligation-reporting", "STATES", 0.97, "approved", "ps-contract-3"),
    ("obligation-data-onboarding", "requirement-governance", "RELATES_TO", 0.95, "approved", "ps-solution-1"),
    ("obligation-data-onboarding", "process-finance", "RELATES_TO", 0.95, "approved", "ps-solution-2"),
    ("obligation-reconciliation", "control-reconcile", "REQUIRES", 0.96, "approved", "ps-solution-2"),
    ("obligation-reporting", "owner-pmo", "OWNED_BY", 0.99, "approved", "ps-contract-3"),
    ("requirement-governance", "component-ingestion", "IMPLEMENTED_BY", 0.97, "approved", "ps-solution-1"),
    ("requirement-cutover", "component-ingestion", "IMPLEMENTED_BY", 0.91, "approved", "ps-contract-4"),
    ("process-finance", "component-ingestion", "USES", 0.96, "approved", "ps-solution-2"),
    ("component-ingestion", "process-finance", "SUPPORTS", 0.96, "approved", "ps-solution-2"),
    ("component-ingestion", "deliverable-pipeline", "PRODUCES", 0.98, "approved", "ps-pmo-1"),
    ("component-ingestion", "workstream-data", "BELONGS_TO", 0.95, "approved", "ps-pmo-1"),
    ("deliverable-pipeline", "obligation-data-onboarding", "SATISFIES", 0.94, "approved", "ps-pmo-1"),
    ("deliverable-catalogue", "obligation-data-onboarding", "SATISFIES", 0.93, "approved", "ps-pmo-1"),
    ("deliverable-reconciliation", "obligation-reconciliation", "SATISFIES", 0.96, "approved", "ps-pmo-1"),
    ("deliverable-pack", "milestone-readiness", "ENABLES", 0.95, "approved", "ps-pmo-3"),
    ("deliverable-pipeline", "milestone-cutover", "DEPENDS_ON", 0.92, "approved", "ps-pmo-2"),
    ("milestone-readiness", "milestone-cutover", "DEPENDS_ON", 0.88, "needs_review", "ps-pmo-3"),
    ("milestone-cutover", "dependency-sap", "DEPENDS_ON", 0.99, "approved", "ps-contract-4"),
    ("dependency-sap", "workstream-data", "IMPACTS", 0.90, "approved", "ps-contract-4"),
    ("deliverable-pipeline", "owner-data-lead", "OWNED_BY", 1.0, "approved", "ps-pmo-4"),
    ("deliverable-catalogue", "owner-data-lead", "OWNED_BY", 0.95, "approved", "ps-pmo-1"),
    ("deliverable-reconciliation", "owner-data-lead", "OWNED_BY", 0.95, "approved", "ps-pmo-1"),
    ("deliverable-pack", "owner-data-lead", "OWNED_BY", 0.90, "approved", "ps-pmo-3"),
    ("workstream-pmo", "owner-pmo", "OWNED_BY", 1.0, "approved", "ps-pmo-4"),
    ("risk-breaks", "control-reconcile", "MITIGATED_BY", 0.88, "needs_review", "ps-solution-2"),
    ("control-reconcile", "owner-data-owner", "OWNED_BY", 0.98, "approved", "ps-contract-2"),
    ("component-agent", "deliverable-pack", "CONSUMES", 0.82, "needs_review", "ps-solution-3"),
    ("component-keyvault", "component-ingestion", "SUPPORTS", 0.98, "approved", "ps-solution-4"),
    ("decision-authority", "obligation-data-onboarding", "RESOLVES", 0.84, "needs_review", "ps-contract-1"),
]


def ingest(db_path: Path = DB_PATH) -> dict:
    conn = reset_db(db_path)
    now = "2026-12-01T02:13:14+05:30"
    ingested = 0
    for doc in DOCUMENTS:
        path = ROOT / doc["file"]
        raw = path.read_bytes()
        sha = hashlib.sha256(raw).hexdigest()
        conn.execute(
            "INSERT INTO documents VALUES (?, ?, ?, ?, ?, ?, ?)",
            (doc["id"], doc["name"], doc["version"], doc["document_type"],
             doc["authoritative"], doc["modified_date"], sha),
        )
    for passage_id, doc_id, section, location, text in PASSAGES:
        conn.execute(
            "INSERT INTO passages VALUES (?, ?, ?, ?, ?, ?)",
            (passage_id, doc_id, section, location, text,
             next(d["version"] for d in DOCUMENTS if d["id"] == doc_id)),
        )
    for entity_id, type_, name, confidence, status, evidence in ENTITIES:
        conn.execute(
            "INSERT INTO entities VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (entity_id, type_, name, "{}", confidence, status, evidence,
             "2026-12-01", "2026-12-01"),
        )
    for index, (source, target, type_, confidence, status, evidence) in enumerate(RELATIONS):
        rel_id = f"rel-{index + 1:03d}"
        conn.execute(
            "INSERT INTO relationships VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (rel_id, source, target, type_, "{}", confidence, status, evidence),
        )
    for doc in DOCUMENTS:
        conn.execute(
            "INSERT INTO ingestion_runs VALUES (?, ?, ?, ?, ?, ?)",
            (f"run-{doc['id']}", doc["id"], "success", now, now,
             "Seeded from sanitised synthetic document"),
        )
    conn.execute(
        "INSERT INTO audit_log(action, object_id, details, created_at) VALUES (?, ?, ?, ?)",
        ("ingest", "all", "Idempotent prototype reset and seed", now),
    )
    conn.commit()
    ingested = len(DOCUMENTS)
    stats = graph_stats(conn)
    conn.close()
    return {"documents": ingested, **stats}


def prepare_docx_documents(uploaded_files: Iterable[tuple[str, bytes]]) -> list[dict]:
    prepared = []
    seen_documents = set()
    total_size = 0
    word_namespace = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    namespaces = {"w": word_namespace}

    def tag(local_name: str) -> str:
        return f"{{{word_namespace}}}{local_name}"

    def paragraph_text(paragraph) -> str:
        return "".join(node.text or "" for node in paragraph.findall(".//w:t", namespaces)).strip()

    for filename, content in uploaded_files:
        safe_filename = Path(filename).name
        if Path(safe_filename).suffix.lower() != ".docx":
            raise ValueError(f"{safe_filename} is not a .docx file.")
        if not content:
            raise ValueError(f"{safe_filename} is empty.")
        if len(prepared) >= MAX_DOCX_FILES:
            raise ValueError(f"Select no more than {MAX_DOCX_FILES} DOCX files.")
        if len(content) > MAX_DOCX_FILE_SIZE:
            raise ValueError(f"{safe_filename} exceeds the 20 MB per-file limit.")
        total_size += len(content)
        if total_size > MAX_DOCX_BATCH_SIZE:
            raise ValueError("The selected DOCX files exceed the 50 MB total limit.")

        content_hash = hashlib.sha256(content).hexdigest()
        document_key = hashlib.sha256(
            f"{safe_filename}\0{content_hash}".encode("utf-8")
        ).hexdigest()[:16]
        if document_key in seen_documents:
            raise ValueError(f"{safe_filename} was selected more than once.")
        seen_documents.add(document_key)

        try:
            with ZipFile(io.BytesIO(content)) as package:
                document_xml_info = package.getinfo("word/document.xml")
                if document_xml_info.file_size > 50 * 1024 * 1024:
                    raise ValueError(
                        f"{safe_filename} expands beyond the 50 MB document XML limit."
                    )
                document_xml = ElementTree.fromstring(
                    package.read("word/document.xml")
                )
        except (BadZipFile, KeyError, ElementTree.ParseError) as exc:
            raise ValueError(f"Could not read {safe_filename} as a valid DOCX file.") from exc

        passages = []
        section = "Document"
        body = document_xml.find(".//w:body", namespaces)
        if body is None:
            raise ValueError(f"{safe_filename} has no document body.")
        paragraph_number = 0
        table_number = 0
        for element in body:
            if element.tag == tag("p"):
                paragraph_number += 1
                text = paragraph_text(element)
                if not text:
                    continue
                style = element.find("w:pPr/w:pStyle", namespaces)
                style_name = style.get(tag("val"), "") if style is not None else ""
                if style_name.lower().startswith("heading"):
                    section = text
                passages.append((section, f"Paragraph {paragraph_number}", text))
            elif element.tag == tag("tbl"):
                table_number += 1
                for row_number, row in enumerate(element.findall("w:tr", namespaces), start=1):
                    cells = []
                    for cell in row.findall("w:tc", namespaces):
                        cell_text = " ".join(
                            text for text in
                            (paragraph_text(p) for p in cell.findall("w:p", namespaces))
                            if text
                        )
                        cells.append(cell_text)
                    text = " | ".join(value for value in cells if value)
                    if text:
                        passages.append(
                            (f"Table {table_number}", f"Row {row_number}", text)
                        )

        if not passages:
            raise ValueError(f"{safe_filename} contains no extractable text.")

        passage_rows = [
            (
                f"pass-{document_key}-{index:04d}",
                section_name,
                location,
                text,
            )
            for index, (section_name, location, text) in enumerate(passages, start=1)
        ]
        prepared.append(
            {
                "id": f"upload-{document_key}",
                "entity_id": f"entity-doc-{document_key}",
                "name": Path(safe_filename).stem,
                "sha256": content_hash,
                "modified_date": datetime.now(timezone.utc).date().isoformat(),
                "passages": passage_rows,
            }
        )

    if not prepared:
        raise ValueError("Select at least one DOCX file.")
    return prepared


def ingest_uploaded_docx(prepared_documents: list[dict], db_path: Path = DB_PATH) -> dict:
    if not prepared_documents:
        raise ValueError("Select at least one DOCX file.")
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=db_path.parent, prefix=f".{db_path.stem}-", suffix=".db", delete=False
    ) as temporary_db:
        temporary_path = Path(temporary_db.name)

    try:
        conn = init_db(temporary_path)
        try:
            now = datetime.now(timezone.utc).isoformat(timespec="seconds")
            for doc in prepared_documents:
                conn.execute(
                    "INSERT INTO documents VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        doc["id"],
                        doc["name"],
                        "uploaded",
                        "Uploaded DOCX",
                        0,
                        doc["modified_date"],
                        doc["sha256"],
                    ),
                )
                for passage_id, section, location, text in doc["passages"]:
                    conn.execute(
                        "INSERT INTO passages VALUES (?, ?, ?, ?, ?, ?)",
                        (passage_id, doc["id"], section, location, text, "uploaded"),
                    )

                first_passage = doc["passages"][0][0]
                conn.execute(
                    """INSERT INTO entities
                       (id, type, name, properties, confidence, status, evidence_id,
                        created_at, modified_at)
                       VALUES (?, 'Document', ?, '{}', 1.0, 'source', ?, ?, ?)""",
                    (doc["entity_id"], doc["name"], first_passage, now, now),
                )
                for passage_id, _, _, text in doc["passages"]:
                    passage_entity_id = passage_id.replace("pass-", "entity-pass-", 1)
                    conn.execute(
                        """INSERT INTO entities
                           (id, type, name, properties, confidence, status, evidence_id,
                            created_at, modified_at)
                           VALUES (?, 'Passage', ?, '{}', 1.0, 'source', ?, ?, ?)""",
                        (passage_entity_id, text[:160], passage_id, now, now),
                    )
                    conn.execute(
                        """INSERT INTO relationships
                           (id, source_id, target_id, type, properties, confidence,
                            status, evidence_id)
                           VALUES (?, ?, ?, 'CONTAINS', '{}', 1.0, 'source', ?)""",
                        (
                            f"rel-{passage_id}",
                            doc["entity_id"],
                            passage_entity_id,
                            passage_id,
                        ),
                    )
                conn.execute(
                    "INSERT INTO ingestion_runs VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        f"run-{doc['id']}",
                        doc["id"],
                        "success",
                        now,
                        now,
                        "Extracted text from uploaded DOCX",
                    ),
                )
            conn.execute(
                """INSERT INTO audit_log(action, object_id, details, created_at)
                   VALUES (?, ?, ?, ?)""",
                (
                    "replace_corpus",
                    "all",
                    f"Replaced corpus with {len(prepared_documents)} uploaded DOCX files",
                    now,
                ),
            )
            conn.commit()
            stats = graph_stats(conn)
        finally:
            conn.close()

        os.replace(temporary_path, db_path)
        return {"documents": len(prepared_documents), **stats}
    finally:
        if temporary_path.exists():
            temporary_path.unlink()


def graph_stats(conn: sqlite3.Connection) -> dict:
    return {
        "entities": conn.execute("SELECT COUNT(*) FROM entities").fetchone()[0],
        "relationships": conn.execute("SELECT COUNT(*) FROM relationships").fetchone()[0],
        "passages": conn.execute("SELECT COUNT(*) FROM passages").fetchone()[0],
        "review": conn.execute("SELECT COUNT(*) FROM entities WHERE status='needs_review'").fetchone()[0]
        + conn.execute("SELECT COUNT(*) FROM relationships WHERE status='needs_review'").fetchone()[0],
    }


def list_entities(conn: sqlite3.Connection, type_: str | None = None) -> list[sqlite3.Row]:
    if type_:
        return conn.execute("SELECT * FROM entities WHERE type=? ORDER BY name", (type_,)).fetchall()
    return conn.execute("SELECT * FROM entities ORDER BY type, name").fetchall()


def entity_detail(conn: sqlite3.Connection, entity_id: str) -> dict:
    entity = conn.execute("SELECT * FROM entities WHERE id=?", (entity_id,)).fetchone()
    outgoing = conn.execute(
        """SELECT r.*, e.name AS target_name, e.type AS target_type
           FROM relationships r JOIN entities e ON e.id=r.target_id
           WHERE r.source_id=? ORDER BY r.type""", (entity_id,)
    ).fetchall()
    incoming = conn.execute(
        """SELECT r.*, e.name AS source_name, e.type AS source_type
           FROM relationships r JOIN entities e ON e.id=r.source_id
           WHERE r.target_id=? ORDER BY r.type""", (entity_id,)
    ).fetchall()
    evidence = conn.execute(
        """SELECT p.*, d.name AS document_name, d.authoritative
           FROM passages p JOIN documents d ON d.id=p.document_id
           WHERE p.id=?""", (entity["evidence_id"],)
    ).fetchone()
    return {"entity": entity, "outgoing": outgoing, "incoming": incoming, "evidence": evidence}


def trace_relationships(conn: sqlite3.Connection, entity_id: str) -> list[sqlite3.Row]:
    return conn.execute(
        """SELECT CASE WHEN r.source_id=? THEN 'OUT' ELSE 'IN' END AS direction,
                  r.type, connected.name AS connected_entity,
                  connected.type AS entity_type, r.confidence, r.status,
                  d.name AS document, p.section, p.location, d.authoritative
           FROM relationships r
           JOIN entities connected
             ON connected.id=CASE WHEN r.source_id=? THEN r.target_id ELSE r.source_id END
           JOIN passages p ON p.id=r.evidence_id
           JOIN documents d ON d.id=p.document_id
           WHERE r.source_id=? OR r.target_id=?
           ORDER BY direction, r.type, connected_entity""",
        (entity_id, entity_id, entity_id, entity_id),
    ).fetchall()


def document_passages(conn: sqlite3.Connection, document_id: str) -> list[sqlite3.Row]:
    return conn.execute(
        """SELECT section, location, text FROM passages
           WHERE document_id=? ORDER BY id""",
        (document_id,),
    ).fetchall()


def search_passages(conn: sqlite3.Connection, query: str, limit: int = 6) -> list[sqlite3.Row]:
    terms = [t.lower() for t in query.replace("?", " ").split() if len(t) > 2]
    rows = conn.execute(
        """SELECT p.*, d.name AS document_name, d.version AS document_version,
                  d.authoritative FROM passages p
           JOIN documents d ON d.id=p.document_id"""
    ).fetchall()
    scored = []
    for row in rows:
        haystack = (row["text"] + " " + row["section"]).lower()
        score = sum(3 for term in terms if term in haystack)
        if score:
            scored.append((score, row))
    scored.sort(key=lambda item: (-item[0], item[1]["document_name"]))
    return [row for _, row in scored[:limit]]


def grounded_answer(conn: sqlite3.Connection, query: str) -> dict:
    passages = search_passages(conn, query)
    if not passages:
        return {"answer": "No sufficiently relevant evidence was found. This answer should not be inferred.", "evidence": [], "confidence": 0.0}
    evidence_ids = [r["id"] for r in passages]
    evidence_placeholders = ",".join("?" for _ in evidence_ids)
    rels = conn.execute(
        f"""SELECT r.type, s.name AS source_name, t.name AS target_name,
                   r.confidence, r.status, r.evidence_id
            FROM relationships r
            JOIN entities s ON s.id=r.source_id JOIN entities t ON t.id=r.target_id
            WHERE r.evidence_id IN ({evidence_placeholders})
            ORDER BY r.confidence DESC""",
        evidence_ids,
    ).fetchall()
    lines = ["Evidence from the most relevant source documents and passages:"]
    for row in passages[:3]:
        lines.append(
            f"- {row['text']} [{row['document_name']} — "
            f"{row['section']}, {row['location']}]"
        )
    evidence = [
        {
            "passage_id": r["id"], "document": r["document_name"],
            "location": f"{r['section']} / {r['location']}",
            "text": r["text"], "authoritative": bool(r["authoritative"]),
        }
        for r in passages[:3]
    ]
    avg = 0.95 if evidence else 0.0
    review_needed = any(r["status"] == "needs_review" for r in rels)
    return {
        "answer": "\n".join(lines),
        "evidence": evidence,
        "confidence": round(avg if isinstance(avg, float) else 0.9, 2),
        "review_needed": review_needed,
    }


def onboarding(conn: sqlite3.Connection, role: str, experience: str = "New") -> list[dict]:
    role = role.lower()
    if conn.execute(
        "SELECT 1 FROM documents WHERE id='doc-contract-v3'"
    ).fetchone() is None:
        role_terms = {
            "data engineer": ("data", "engineering", "technical", "architecture"),
            "agent": ("agent", "ai", "model", "security", "assistant"),
            "pmo": ("delivery", "milestone", "plan", "owner", "reporting"),
        }
        terms = next(
            (keywords for key, keywords in role_terms.items() if key in role),
            ("programme", "delivery", "data"),
        )
        rows = conn.execute(
            """SELECT p.id, p.section, p.text, d.name
               FROM passages p JOIN documents d ON d.id=p.document_id
               ORDER BY d.name, p.id"""
        ).fetchall()
        ranked = sorted(
            rows,
            key=lambda row: sum(
                term in f"{row['section']} {row['text']}".lower() for term in terms
            ),
            reverse=True,
        )
        max_steps = {"new": 4, "some programme experience": 3, "experienced": 2}
        limit = max_steps.get(experience.lower(), 4)
        selected = ranked[:limit]
        return [
            {
                "step": str(index),
                "section": f"{row['name']} — {row['section']}",
                "rationale": f"Review this source passage for role-relevant context: {row['text']}",
                "passage_id": row["id"],
            }
            for index, row in enumerate(selected, start=1)
        ]

    if "data engineer" in role:
        steps = [
            ("1", "Contract Section 4 - Data Responsibilities", "Understand ownership and the onboarding deadline.", "ps-contract-1"),
            ("2", "Solution Sections 2-3 - Architecture and Data Flows", "Learn the ingestion architecture and reconciliation controls.", "ps-solution-1"),
            ("3", "Plan Section 3 - Workstreams", "Identify delivery team boundaries and owned deliverables.", "ps-pmo-1"),
            ("4", "Plan Section 5 - Milestones", "Map deliverables to cutover and readiness milestones.", "ps-pmo-2"),
        ]
    elif "agent" in role:
        steps = [
            ("1", "Solution Section 5 - Agent Platform", "Understand approved evidence retrieval for assistant answers.", "ps-solution-3"),
            ("2", "Contract Section 4 - Data Responsibilities", "Learn which data obligations must remain traceable.", "ps-contract-1"),
            ("3", "Solution Section 7 - Security", "Learn secret and least-privilege requirements.", "ps-solution-4"),
            ("4", "Plan Section 7 - Ownership", "Understand accountable owners and escalation paths.", "ps-pmo-4"),
        ]
    else:
        steps = [
            ("1", "Plan Section 3 - Workstreams", "Get a programme-wide delivery map.", "ps-pmo-1"),
            ("2", "Contract Section 6 - Reporting", "Learn reporting obligations and PMO cadence.", "ps-contract-3"),
            ("3", "Plan Section 5 - Milestones", "Understand dependencies and cutover sequencing.", "ps-pmo-2"),
            ("4", "Plan Section 7 - Ownership", "Identify accountable roles and decision points.", "ps-pmo-4"),
        ]
    return [{"step": step, "section": section, "rationale": rationale,
             "passage_id": pid} for step, section, rationale, pid in steps]


def conflicts(conn: sqlite3.Connection) -> list[dict]:
    return [
        {
            "field": "Production cutover date",
            "values": "Contract V3 and Delivery Plan V4 both state 30 September 2026",
            "authoritative": "Contract V3 and Delivery Plan V4 agree",
            "status": "resolved",
        },
        {
            "field": "Milestone sequencing",
            "values": "Plan text links readiness review to cutover, but the extracted dependency is only 0.88 confidence",
            "authoritative": "No separate approval; Delivery Plan V4 currently preferred",
            "status": "needs_review",
        },
        {
            "field": "Agent/knowledge graph relationship",
            "values": "Agent platform may consume the onboarding pack, but this link is not explicitly approved",
            "authoritative": "Solution Overview V2; relationship not authoritative",
            "status": "needs_review",
        },
    ]


def change_impact(conn: sqlite3.Connection, document_id: str) -> list[dict]:
    rows = conn.execute(
        """SELECT DISTINCT r.id, r.type, s.name AS source_name, t.name AS target_name,
                         r.status, r.confidence
           FROM relationships r
           JOIN entities s ON s.id=r.source_id JOIN entities t ON t.id=r.target_id
           JOIN passages p ON p.id=r.evidence_id
           WHERE p.document_id=? ORDER BY r.status DESC, r.confidence DESC""",
        (document_id,),
    ).fetchall()
    return [dict(r) for r in rows]
