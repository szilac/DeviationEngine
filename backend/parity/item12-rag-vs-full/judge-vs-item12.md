# Parity: item12-rag-vs-full vs item12

Judge model: `gemini-4-neon-xhigh`

| Mode | Case | Verdict | date_adherence | event_adherence | sections | grounding | continuity |
|---|---|---|---|---|---|---|---|
| full | grounded | ok | 5→5 | 5→5 | 5→5 | 5→4 | 5→5 |
| full | speculative | ok | 5→5 | 5→5 | 5→5 | 4→5 | 5→5 |
| full | skeleton_edited | ok | 5→5 | 5→5 | 5→5 | 5→4 | 5→5 |
| full | extension | ok | 5→4 | 5→4 | 5→5 | 4→5 | 5→5 |
| rag | grounded | **FLAGGED** | – | – | – | – | – |
| rag | speculative | **FLAGGED** | – | – | – | – | – |
| rag | skeleton_edited | **FLAGGED** | – | – | – | – | – |
| rag | extension | **FLAGGED** | – | – | – | – | – |

## rag/grounded
- candidate: run missing

## rag/speculative
- candidate: run missing

## rag/skeleton_edited
- candidate: run missing

## rag/extension
- candidate: run missing
