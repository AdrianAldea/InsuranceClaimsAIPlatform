"""The fraud model's release gate. Runs in CI, without training or MLflow.

    uv run --group ml python -m ml.fraud.check                     # the file against itself
    uv run --group ml python -m ml.fraud.check --before old.json   # and against an older one

It fails when

* the numbers in ``fraud_model.json`` do not give the results written in the same file (the
  file was edited by hand, or the invented claims or the features changed without training);
* on the same held-out claims, PR-AUC is more than 0.05 below the older model's.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from claims_worker.rules.fraud import MODEL_FILE, FraudModel
from ml.fraud.invented import fingerprint
from ml.fraud.train import MAX_DROP, all_claims, make_split, measure, version_of


def problems(model_file: Path, before_file: Path | None = None) -> list[str]:
    """Every reason to refuse the model; an empty list means it may be used."""
    parts = make_split()
    recorded = json.loads(model_file.read_text(encoding="utf-8"))
    model = FraudModel.load(model_file)
    found: list[str] = []
    if version_of(model) != model.version:
        found.append(f"the numbers were changed after training (version {model.version})")
    if fingerprint(all_claims(parts)) != recorded["trained_on"]["fingerprint"]:
        found.append("the invented claims changed since training: train again")
    metrics = measure(model, parts.held_out)
    if metrics != recorded["held_out"]:
        found.append(f"measured {metrics}, but the file says {recorded['held_out']}")
    if before_file:
        before = measure(FraudModel.load(before_file), parts.held_out)["pr_auc"]
        if metrics["pr_auc"] < before - MAX_DROP:
            found.append(f"PR-AUC fell from {before} to {metrics['pr_auc']}, over {MAX_DROP}")
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check the fraud model")
    parser.add_argument("model", nargs="?", type=Path, default=MODEL_FILE)
    parser.add_argument("--before", type=Path, help="the model file to compare with")
    args = parser.parse_args(argv)
    found = problems(args.model, args.before)
    for problem in found:
        print(f"REFUSED: {problem}")
    if not found:
        print(f"Fraud model {FraudModel.load(args.model).version}: results confirmed")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
