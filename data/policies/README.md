# Invented policy wordings

Everything here is invented for this project. No text is copied from a real insurer.

Each file is one **wording version** of one product. A customer's policy points to the
wording version that was current when the policy term started (the .NET policy service
answers this with `get_policy`). The wording does **not** change in the middle of a term.

| File | Product | Wording version | Sold from | Sold until |
| --- | --- | --- | --- | --- |
| `comprehensive-2025.md` | Comprehensive | COMP-2025 | 2025-01-01 | 2026-01-01 (exclusive) |
| `comprehensive-2026.md` | Comprehensive | COMP-2026 | 2026-01-01 | open |

## Format rules (the loader, `retrieval/wordings.py`, depends on them)

* The file starts with a front matter block between `---` lines.
* Every clause is a level-3 heading `### <number> <title>`, for example `### 4.2 Collision while parked`.
* The clause text runs until the next heading. One clause becomes one search chunk.
* The clause type is written on the first line of the text as `Type: cover`, `exclusion`,
  `definition`, `condition`, `limit` or `excess`.
* References to other clauses are written as `see 6.1`, so they can be stored as links.

## What changed from 2025 to 2026

| Clause | 2025 | 2026 |
| --- | --- | --- |
| 1.2 Words with a special meaning | | Defines "unknown driver" |
| 4.2 Collision while parked | No police report needed | Police report needed when the other driver is unknown (see 8.3) |
| 5.3 Glass | Excess applies | No excess for repair; excess for replacement |
| 6.1 Wear and earlier damage | Earlier damage excluded | Same, plus cosmetic work on undamaged panels |
| 8.3 Police report | Only for theft | Theft, and parking damage by an unknown driver |

These differences are what the date-aware search must get right: a claim under a 2025
policy term must never be judged with a 2026 clause.
