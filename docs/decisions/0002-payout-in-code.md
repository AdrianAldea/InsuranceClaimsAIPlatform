# 2. Payout is calculated in code; a model only proposes excluded lines

Date: 2026-12-20. Status: accepted.

**Context.** Language models make arithmetic mistakes and cannot be audited the way code can.
Every euro of a payout must be explainable and repeatable.

**Decision.** `claims_worker.rules.payout` calculates every amount with `Decimal`. The
coverage agent may only return the IDs of estimate lines to exclude, each with a clause. The
rules package imports no AI library.

**Consequences.** Payout rules must be written by hand for each cover type. In exchange, the
same input always gives the same amount, and tests cover every rule.
