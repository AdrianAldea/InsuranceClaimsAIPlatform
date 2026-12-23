# 8. Documents and photos are read on one's own PC, and compared by code

Date: 2026-12-23. Status: accepted.

## Context

Phase 3 adds scans and photos. Their contents must reach the handler with a source ("where does
it say that?"), must not cost anything per call, and come from strangers: a file can be damaged,
huge, or written to give orders to a model.

## Decision

* **Models point, code checks.** The document agent returns a value and a quote; code finds the
  quote in the document and keeps its place. The photo agent picks damaged parts from a fixed
  list; code compares them with the estimate. No amount and no refusal comes from either.
* **One format for all text**: rows with a page and a rectangle (`claims_documents.layout`).
  pdfplumber and Docling both produce it, so nothing after them knows which one read the file.
* **Docling in a container without internet**, off by default (`--profile scans`), because it
  needs about 5 GB. The worker reaches it over HTTP.
* **A digital estimate is read during the upload, everything else by the worker.** A customer
  gets an answer at once, and a slow model never holds a request.
* **The API reads an upload in a process of its own**, with 15 seconds and 300 MB (added after a test
  with a PDF of 3.6 KB that took the API 10 seconds and 520 MB). A quarter of a second for each file is
  the price. A thread would be cheaper, but nothing can stop a thread.
* **Files are in a Docker volume**, named by their SHA-256, no longer in PostgreSQL.
* **`Horizon-Labs/prompt-injection-guard-small` instead of Llama Prompt Guard 2** for the check
  for hidden instructions.

## Alternatives

| Option | Why not |
| --- | --- |
| Let the vision model read the scans | It would give text without positions, and could change an amount without a trace |
| Docling inside the worker | PyTorch in the worker's image, and a stranger's file parsed next to the database password |
| Llama Prompt Guard 2 | Meta approves each download by hand, so the app would not start from a fresh clone. It is made for prompts that a user types: its own comparison finds 15% of instructions planted in documents, against 98% for the one used here |
| Ask the vision model an open question | In a test it repeated the same door 90 times and named doors that the car does not have |

## Consequences

* The estimate must have the layout of the sample. Another layout is refused, not guessed.
* A photo check is a hint. The handler sees the photo next to it.
* About 12 GB more on disk for everything: vision model 6, Docling 5, classifier 0.3.
