import html
import sqlite3

import networkx as nx
import pandas as pd
import streamlit as st

import iris_kg


st.set_page_config(page_title="IRIS Knowledge Graph", layout="wide")
st.title("IRIS Programme Knowledge Graph")


@st.cache_resource
def get_db():
    conn = iris_kg.init_db()
    if conn.execute("SELECT COUNT(*) FROM entities").fetchone()[0] == 0:
        conn.close()
        iris_kg.ingest()
    return iris_kg.connect()


conn = get_db()


def evidence_table(evidence):
    if not evidence:
        st.info("No source evidence retrieved.")
        return
    for item in evidence:
        badge = "Authoritative" if item["authoritative"] else "Non-authoritative"
        with st.expander(f"{item['document']} - {item['location']} ({badge})"):
            st.write(item["text"])


def graph_html():
    entities = iris_kg.list_entities(conn)
    graph = nx.Graph()
    for entity in entities:
        graph.add_node(entity["id"], name=entity["name"], type=entity["type"])
    rels = conn.execute(
        "SELECT source_id, target_id, type, confidence, status FROM relationships"
    ).fetchall()
    for rel in rels:
        graph.add_edge(rel["source_id"], rel["target_id"], type=rel["type"], confidence=rel["confidence"], status=rel["status"])

    positions = nx.spring_layout(graph, seed=12, k=0.85)
    width, height = 1000, 620
    node_colors = {
        "Document": "#334155", "Section": "#64748b", "Obligation": "#dc2626",
        "Requirement": "#ea580c", "BusinessProcess": "#d97706", "Workstream": "#7c3aed",
        "SolutionComponent": "#2563eb", "Deliverable": "#059669", "Milestone": "#0891b2",
        "Dependency": "#be123c", "Owner": "#65a30d", "Risk": "#e11d48",
        "Control": "#16a34a", "Decision": "#9333ea",
    }
    lines = [f'<svg viewBox="0 0 {width} {height}" width="100%" height="620" xmlns="http://www.w3.org/2000/svg">']
    for source, target, data in graph.edges(data=True):
        x1 = (positions[source][0] + 1) * width / 2
        y1 = (1 - positions[source][1]) * height / 2
        x2 = (positions[target][0] + 1) * width / 2
        y2 = (1 - positions[target][1]) * height / 2
        color = "#ef4444" if data["status"] == "needs_review" else "#94a3b8"
        dash = 'stroke-dasharray="5 5"' if data["status"] == "needs_review" else ""
        lines.append(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{color}" stroke-width="1.5" {dash}/>')
    for node_id, data in graph.nodes(data=True):
        x = (positions[node_id][0] + 1) * width / 2
        y = (1 - positions[node_id][1]) * height / 2
        color = node_colors.get(data["type"], "#475569")
        label = html.escape(data["name"])
        if len(label) > 27:
            label = label[:24] + "..."
        lines.append(
            f'<circle cx="{x:.1f}" cy="{y:.1f}" r="18" fill="{color}" stroke="#fff" stroke-width="2"/>'
            f'<text x="{x:.1f}" y="{y + 34:.1f}" text-anchor="middle" font-size="11" fill="#0f172a">{label}</text>'
        )
    lines.append("</svg>")
    return "".join(lines)


with st.sidebar:
    st.header("Programme controls")
    with st.expander("Upload a DOCX corpus", expanded=True):
        st.warning(
            "Submitting DOCX files replaces the current corpus. Select up to 20 "
            ".docx files, 20 MB each and 50 MB total."
        )
        st.caption(
            "Extracted text is stored in local SQLite and linked to source "
            "passages; the prototype does not infer domain entities. Original "
            "uploaded files are not retained."
        )
        uploads = st.file_uploader(
            "Choose one or more Word documents",
            type=["docx"],
            accept_multiple_files=True,
            key="docx_corpus_upload",
        )
        if st.button(
            "Replace corpus with uploaded files",
            disabled=not uploads,
            use_container_width=True,
        ):
            try:
                prepared = iris_kg.prepare_docx_documents(
                    [(upload.name, upload.getvalue()) for upload in uploads]
                )
            except ValueError as exc:
                st.error(str(exc))
            else:
                conn.close()
                try:
                    result = iris_kg.ingest_uploaded_docx(prepared)
                except (OSError, sqlite3.Error) as exc:
                    st.cache_resource.clear()
                    conn = get_db()
                    st.error(f"Could not replace the corpus: {exc}")
                else:
                    st.cache_resource.clear()
                    conn = get_db()
                    st.success(
                        f"Replaced corpus with {result['documents']} documents, "
                        f"{result['entities']} graph nodes, and "
                        f"{result['relationships']} provenance links."
                    )

    stats = iris_kg.graph_stats(conn)
    c1, c2 = st.columns(2)
    c1.metric("Entities", stats["entities"])
    c2.metric("Relationships", stats["relationships"])
    st.metric("Source passages", stats["passages"])
    st.metric("Human review items", stats["review"])
    if st.button("Re-ingest synthetic corpus", use_container_width=True):
        conn.close()
        result = iris_kg.ingest()
        st.cache_resource.clear()
        st.success(f"Ingested {result['documents']} documents; {result['entities']} entities and {result['relationships']} relationships.")
        st.rerun()

seeded_corpus = (
    conn.execute(
        """SELECT COUNT(*) FROM documents
           WHERE id IN ('doc-contract-v3', 'doc-solution-v2', 'doc-pmo-v4')"""
    ).fetchone()[0]
    == 3
)
st.caption(
    "Synthetic, traceable prototype - no confidential or public-source data"
    if seeded_corpus
    else "Uploaded DOCX corpus - extracted text remains in the local SQLite database"
)

tab_overview, tab_ask, tab_trace, tab_onboard, tab_exceptions = st.tabs(
    ["Overview & Graph", "Grounded Q&A", "Traceability", "Onboarding", "Exceptions"]
)

with tab_overview:
    st.subheader("Knowledge graph")
    st.components.v1.html(graph_html(), height=640, scrolling=True)

    left, right = st.columns([1, 2])
    with left:
        entity_type = st.selectbox(
            "Filter entity type",
            ["All"] + sorted({row["type"] for row in iris_kg.list_entities(conn)}),
        )
        entities = iris_kg.list_entities(conn, None if entity_type == "All" else entity_type)
        entity_choice = st.selectbox("Entity", [f"{row['id']} | {row['name']}" for row in entities])
    with right:
        entity_id = entity_choice.split(" | ", 1)[0]
        detail = iris_kg.entity_detail(conn, entity_id)
        st.markdown(f"### {detail['entity']['name']}")
        st.write(f"Type: **{detail['entity']['type']}** | Confidence: **{detail['entity']['confidence']:.2f}** | Status: **{detail['entity']['status']}**")
        evidence_table([{
            "document": detail["evidence"]["document_name"],
            "location": f"{detail['evidence']['section']} / {detail['evidence']['location']}",
            "text": detail["evidence"]["text"],
            "authoritative": detail["evidence"]["authoritative"],
        }] if detail["evidence"] else [])

        rows = []
        for rel in detail["outgoing"]:
            rows.append({"direction": "OUT", "type": rel["type"], "connected entity": rel["target_name"], "confidence": rel["confidence"], "status": rel["status"]})
        for rel in detail["incoming"]:
            rows.append({"direction": "IN", "type": rel["type"], "connected entity": rel["source_name"], "confidence": rel["confidence"], "status": rel["status"]})
        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

with tab_ask:
    st.subheader("Ask a grounded question")
    question = st.text_input(
        "Question",
        value=(
            "Which documents define the data onboarding responsibilities, and what deliverables depend on them?"
            if seeded_corpus
            else ""
        ),
        placeholder="Ask a question about the uploaded documents",
    )
    if st.button("Ask", type="primary", disabled=not question.strip()):
        result = iris_kg.grounded_answer(conn, question)
        st.markdown(result["answer"])
        st.caption(f"Retrieval confidence: {result['confidence']:.2f}")
        if result.get("review_needed"):
            st.warning("Some connected relationships require human review.")
        evidence_table(result["evidence"])

with tab_trace:
    st.subheader("Traceability")
    if seeded_corpus:
        obligation_ids = {
            "Data onboarding obligation": "obligation-data-onboarding",
            "Reconciliation and notification obligation": "obligation-reconciliation",
            "Monthly delivery status reporting": "obligation-reporting",
        }
        selected_obligation = st.selectbox(
            "Start at obligation",
            list(obligation_ids),
        )
        obligation_id = obligation_ids[selected_obligation]
        detail = iris_kg.entity_detail(conn, obligation_id)
        st.markdown(f"**Selected obligation:** {detail['entity']['name']}")
        trace = iris_kg.trace_relationships(conn, obligation_id)
        if trace:
            st.dataframe(
                pd.DataFrame([dict(row) for row in trace]),
                use_container_width=True,
                hide_index=True,
            )
        else:
            st.info("No graph relationships are linked to this obligation.")
    else:
        st.info(
            "For uploaded DOCX files, traceability follows each selected document "
            "to its extracted source passages. The prototype does not infer "
            "obligation-to-owner relationships from arbitrary documents."
        )
        documents = conn.execute(
            "SELECT id, name FROM documents ORDER BY name"
        ).fetchall()
        if documents:
            document_options = {}
            for row in documents:
                label = row["name"]
                if label in document_options:
                    label = f"{label} [{row['id'][-6:]}]"
                document_options[label] = row["id"]
            selected_document = st.selectbox(
                "Source document", list(document_options)
            )
            passages = iris_kg.document_passages(
                conn, document_options[selected_document]
            )
            st.metric("Source passages", len(passages))
            st.dataframe(
                pd.DataFrame([dict(row) for row in passages]),
                use_container_width=True,
                hide_index=True,
            )

with tab_onboard:
    st.subheader("Role-based onboarding")
    role = st.selectbox("Colleague role", ["New data engineer", "Agent developer", "PMO lead"])
    experience = st.selectbox("Experience", ["New", "Some programme experience", "Experienced"])
    for item in iris_kg.onboarding(conn, role, experience):
        with st.expander(f"{item['step']} - {item['section']}"):
            st.write(item["rationale"])
            passage = conn.execute(
                """SELECT p.*, d.name AS document_name, d.authoritative
                   FROM passages p JOIN documents d ON d.id=p.document_id WHERE p.id=?""",
                (item["passage_id"],),
            ).fetchone()
            if passage:
                evidence_table([{
                    "document": passage["document_name"],
                    "location": f"{passage['section']} / {passage['location']}",
                    "text": passage["text"],
                    "authoritative": passage["authoritative"],
                }])

with tab_exceptions:
    left, right = st.columns(2)
    with left:
        st.subheader("Conflict handling")
        if seeded_corpus:
            st.dataframe(pd.DataFrame(iris_kg.conflicts(conn)), use_container_width=True, hide_index=True)
        else:
            st.info(
                "Conflict examples are curated for the original sample corpus. "
                "Uploaded DOCX files are not automatically checked for conflicts."
            )
    with right:
        st.subheader("Low-confidence review queue")
        rows = conn.execute(
            """SELECT id, type, name, confidence, status, evidence_id
               FROM entities WHERE status='needs_review'
               UNION ALL
               SELECT r.id, r.type, s.name || ' -> ' || t.name, r.confidence,
                      r.status, r.evidence_id
               FROM relationships r
               JOIN entities s ON s.id=r.source_id JOIN entities t ON t.id=r.target_id
               WHERE r.status='needs_review'"""
        ).fetchall()
        st.dataframe(pd.DataFrame([dict(row) for row in rows]), use_container_width=True, hide_index=True)

    st.subheader("Document change impact")
    document = st.selectbox(
        "Document version",
        [(row["id"], row["name"] + " " + row["version"]) for row in conn.execute("SELECT * FROM documents")],
        format_func=lambda item: item[1],
    )
    impact = iris_kg.change_impact(conn, document[0])
    st.dataframe(pd.DataFrame(impact), use_container_width=True, hide_index=True)
