# IRIS Knowledge Graph Architecture

![IRIS Knowledge Graph architecture diagram](architecture.svg)

## Current prototype and production extension

```mermaid
flowchart LR
    subgraph Inputs
        A[Bundled synthetic Markdown or uploaded DOCX files]
    end
    subgraph Deterministic["Deterministic processing - implemented"]
        B[Parse and hash sources; seed sample or extract DOCX paragraphs and tables]
    end
    subgraph AI["AI / LLM assistance - production option, not enabled"]
        C[Propose candidate entities, relationships, and summaries]
    end
    subgraph Validation["Validation and human review"]
        D[Validate schema, source evidence, and confidence]
        E[Review queue for uncertain or conflicting items]
    end
    subgraph Store["Knowledge graph and storage - implemented with SQLite"]
        F[(SQLite documents, passages, entities, relationships)]
    end
    subgraph Experience["Application - implemented"]
        G[Keyword evidence retrieval]
        H[Grounded Q&A with source citations]
        I[Graph, traceability, onboarding, exceptions]
    end
    A --> B --> D --> F
    B -. optional candidate generation .-> C -. suggestions only .-> D
    D -->|Needs human review| E
    E -. approval action not implemented .-> F
    F --> G --> H
    F --> I
```

The solid path describes the working local prototype. The bundled corpus uses curated synthetic data; uploaded DOCX files create document and passage nodes linked by provenance, not inferred domain entities. DOCX upload extracts paragraphs and tables locally, replaces the active corpus, and does not retain the original file. The prototype does not call an LLM. The dashed AI path is a proposed production capability only. The UI presents review items, but a person cannot approve or reject them through the prototype.

## Production target

For production, add managed document parsing, optional AI candidate extraction, explicit human approval and audit, a scalable graph/search store, and authenticated APIs. Candidate AI output must remain untrusted until evidence, schema, confidence and human-review controls pass. See the productionisation section in [README.md](README.md).
