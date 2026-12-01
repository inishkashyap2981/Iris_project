# IRIS Knowledge Graph Assistant

A local Streamlit prototype that turns synthetic IRIS documents or user-uploaded DOCX files into a provenance-linked graph and grounded assistant.

## Run

```bash
cd "/Users/in20662847/project/Iris project"
python3 -m pip install -r requirements.txt
python3 -m streamlit run app.py
```

Open the URL printed by Streamlit (normally `http://localhost:8501`).

## Run tests

```bash
python3 -m pytest -q
```

## Technologies used

- Python 3 for ingestion, retrieval, and application logic.
- Streamlit for the browser UI and DOCX uploader.
- SQLite for documents, passages, entities, relationships, and ingestion/audit records.
- NetworkX for graph layout and pandas for result tables.
- Python standard-library ZIP/XML modules for local DOCX text extraction.
- No external LLM, hosted model, or third-party API is called at runtime.

## Prototype features

- SQLite graph persistence with documents, passages, entities and relationships.
- 30+ synthetic entities and 30+ relationships from three synthetic documents.
- Source passage, section/location, document version and authoritative flag.
- Grounded retrieval answers with citations and no external LLM dependency.
- Selected-obligation relationship and source-provenance traceability.
- Role and experience-aware onboarding paths.
- Conflict, low-confidence review and document change-impact views.
- Human-review statuses prevent low-confidence links being presented as approved facts.
- Browser upload for replacing the active corpus with one or more DOCX files.

## Upload a corpus in the browser

1. Start the app and expand **Upload a DOCX corpus** in the sidebar.
2. Select the five numbered challenge documents (`01` through `05`) in `data/Synthetic_IRIS_Style_Challenge_Pack/`. `00_Candidate_Read_Me.docx` is an instruction file, not a source document.
3. Click **Replace corpus with uploaded files**. This replaces the active SQLite corpus; use **Re-ingest synthetic corpus** to restore the bundled sample.

Uploads are limited to 20 `.docx` files, up to 20 MB each and 50 MB total. Paragraphs and tables are extracted locally; the original DOCX files are not retained. Uploaded text is stored in the local SQLite database. Each document and extracted passage is linked with provenance. The uploader does not perform AI entity extraction: uploaded graph nodes represent documents and passages, with `CONTAINS` links. Keyword Q&A and role-based onboarding use those passages. Obligation chains and conflict scenarios remain specific to the bundled corpus and are not inferred for uploads.

## Assumptions

- The three Markdown seed files and five numbered DOCX challenge inputs are synthetic challenge materials, not real IRIS or client documents. `00_Candidate_Read_Me.docx` is included as pack documentation.
- The bundled corpus uses a curated deterministic catalogue of entities and relationships. Uploaded DOCX files produce document/passage nodes, not inferred domain entities or relationships.
- The prototype is a single-user local demonstration. It is not designed for concurrent production workloads.
- The challenge's AI-assisted extraction/recommendation capability is represented as a production extension, not an enabled runtime feature.

## Synthetic data

The bundled source documents are in `data/` (three Markdown seed files and the five numbered DOCX challenge inputs). They are fabricated for this challenge and must not be mistaken for a real IRIS or client artefact.

## Architecture

See [architecture.md](architecture.md) and the standalone [architecture diagram](architecture.svg). The prototype separates:

1. **Deterministic ingestion** - seeded Markdown catalogue or uploaded DOCX paragraph/table extraction, document hashes, and SQLite replacement.
2. **Graph persistence** - SQLite tables for provenance, entities, relationships and audit runs.
3. **Retrieval** - deterministic keyword passage retrieval and evidence-backed response assembly.
4. **Human review** - `needs_review` statuses and an exception queue for low-confidence or ambiguous graph items. The prototype surfaces items for review; it does not implement approval actions.

### Deterministic vs AI-assisted steps

- **Implemented, deterministic:** the bundled synthetic catalogue is seeded from code; uploaded DOCX files are parsed locally into source passages. Keyword retrieval selects matching passages, and answers quote those passages with citations.
- **Not implemented at runtime:** LLM-based extraction, AI-generated summaries or recommendations, semantic/vector retrieval, and an autonomous AI agent. No AI service is called.
- **Production proposal:** an AI model may suggest entities and relationships, but only after schema/provenance validation and human approval should those suggestions be written to a graph.

### Human validation

- Treat uploaded content and extracted passages as source material, not verified facts.
- In the bundled sample graph, `needs_review` items and conflicts are surfaced in the Exceptions view; an authorized reviewer would need to resolve them before relying on them.
- The app does not provide approve/reject actions. Uploaded DOCX content is not automatically checked for entity correctness or conflicts, so users must validate it outside this prototype.

For production, a deterministic parser would process Word/PDF/PPTX/XLSX and an optional AI service (Azure OpenAI or Foundry) could propose candidate extractions. Schema/provenance validation and human approval would gate publication to Azure SQL or Cosmos DB Gremlin. Azure AI Search would provide hybrid retrieval and APIM/Entra ID would protect APIs.

## Personal implementation / AI acceleration

AI coding assistance accelerated the repository and prototype implementation, including application and test scaffolding. The implementation author reviewed the architecture and functional scope and derived the required scenarios from the challenge. No external LLM is used at runtime. This describes the current division of work; update it if your own contribution differs.

## Security approach

- Prototype uses local SQLite and synthetic documents only.
- No authentication is enabled; production requires Entra ID, RBAC and private networking.
- No secrets are configured or required. Upload only documents you are authorized to process; extracted text is persisted in the local SQLite database.
- The database is local and is not encrypted by the application; protect the machine and its filesystem.
- Do not use this prototype to make operational, contractual or personnel decisions.

## Limitations and known risks

- Retrieval is keyword-based, not semantic/vector retrieval.
- Seed entities and relationships are curated; they are not generated from arbitrary documents.
- Low-confidence results are flagged, not silently promoted, but review/approval workflow actions are not implemented.
- Re-ingesting the bundled corpus resets the prototype database to the deterministic seed state; uploading a DOCX corpus replaces that state.
- The app has no authentication, authorization, multi-user isolation, backup/restore, or production-grade audit retention.
- The curated corpus and tests demonstrate selected scenarios only; they do not establish extraction accuracy, completeness, or suitability for real programme data.
- DOCX extraction covers paragraphs and tables, but not headers, footers, comments, images, tracked changes, or page-level coordinates.
- Conflicts and low-confidence relationships are not automatically discovered in uploaded documents.
- Browser-rendered graph layout and keyword search are demonstration features and may not scale to large corpora.

## Five-minute demo

Follow [demo/5-minute-demo.md](demo/5-minute-demo.md) for a timed walkthrough covering graph counts, provenance-backed Q&A, traceability, onboarding, and both exception scenarios.

## Productionisation

- Add document parser and a content-addressed blob store.
- Use incremental, idempotent ingestion keyed by document ID and SHA-256.
- Use AI only to propose candidate entities/relationships; apply schema validation, evidence checks, confidence thresholds and human approval before publication.
- Add queue retries, dead-letter queues, schema validation and PII classification.
- Replace in-memory retrieval with Azure AI Search hybrid search and reranking.
- Add provenance on every edge and versioned graph snapshots.
- Require dual review for autonomous relationship creation.
- Add OpenTelemetry traces and structured logs for ingestion, retrieval and answer generation.
- Add evaluation sets for groundedness, citation accuracy, conflict detection and refusal behaviour.
- Add Entra ID authentication, RBAC, private networking, encryption, key management, backup/restore and retention controls.
- Load-test the graph store and retrieval path, then define SLOs, capacity targets, cost controls and disaster-recovery objectives.
