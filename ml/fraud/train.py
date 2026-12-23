"""Train the fraud model, record the run in MLflow, and write the file the worker uses.

    uv run --group ml python -m ml.fraud.train            # train and record only
    uv run --group ml python -m ml.fraud.train --write    # also replace fraud_model.json
    uv run --group ml mlflow ui --backend-store-uri sqlite:///mlruns/mlflow.db

The steps, and why:

1. Three groups of claims: 3,000 to learn from, 2,000 to choose with, and 5,000 held out for
   the numbers we report. A model tested on claims it has seen looks better than it is. The
   held-out group is large because only 8% are fraud: with 80 of them, luck moves the result
   by 0.1 or more.
2. Train a logistic regression and gradient boosting. Logistic regression wins unless the
   other is clearly better, because its reasons are exact and it fits in a small JSON file.
3. Calibrate: of the claims that get 0.30, about 30% should really be fraud.
4. Choose the referral threshold on the claims for choosing, not on the reported ones.
5. Refuse a model whose result is more than 0.05 below the one in use (the plan's gate).

The measure is PR-AUC (average precision). With 8% fraud, "always say honest" is right 92%
of the time, so plain accuracy says nothing. A random score has a PR-AUC of about 0.08.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from statistics import median
from typing import Any

import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss

from claims_worker.rules.fraud import MODEL_FILE, FraudModel, features
from ml.fraud.invented import COUNT, SEED, LabelledClaim, fingerprint, make_claims

TRAIN = 3000  # the other 2,000 are for choosing
CLEARLY_BETTER = 0.03  # how much more PR-AUC gradient boosting needs to win
MAX_DROP = 0.05
STORE = Path(__file__).resolve().parents[2] / "mlruns"
NAME = "claims-fraud"


@dataclass(frozen=True)
class Split:
    train: list[LabelledClaim]
    choose: list[LabelledClaim]
    held_out: list[LabelledClaim]


def make_split() -> Split:
    """The claims are made independently of each other, so their order carries no information."""
    claims = make_claims()
    return Split(claims[:TRAIN], claims[TRAIN:], make_claims(seed=SEED + 1))


def all_claims(parts: Split) -> list[LabelledClaim]:
    return [*parts.train, *parts.choose, *parts.held_out]


def labels(claims: list[LabelledClaim]) -> Any:
    return np.array([claim.fraud for claim in claims], dtype=int)


def scores(model: FraudModel, claims: list[LabelledClaim]) -> Any:
    """What the worker would calculate, before rounding to two decimals."""
    logits = np.array(
        [model.intercept + sum(model.contributions(c.facts).values()) for c in claims]
    )
    return 1 / (1 + np.exp(-logits))


def usual_costs(claims: list[LabelledClaim]) -> dict[str, float]:
    """The middle repair cost per kind of damage, over the honest training claims."""
    costs: dict[str, list[float]] = {}
    for claim in claims:
        if not claim.fraud and claim.facts.incident_type:
            costs.setdefault(claim.facts.incident_type, []).append(
                float(claim.facts.estimate_total)
            )
    return {kind: round(median(values), 2) for kind, values in sorted(costs.items())}


def table(claims: list[LabelledClaim], typical: dict[str, float]) -> tuple[list[str], Any]:
    """One row per claim, one column per feature. Unknown values are NaN."""
    rows = [features(claim.facts, typical) for claim in claims]
    names = list(rows[0])
    return names, np.array([[row[name] for name in names] for row in rows], dtype=float)


def train_logistic(parts: Split, typical: dict[str, float]) -> FraudModel:
    names, x = table(parts.train, typical)
    averages, spread = np.nanmean(x, axis=0), np.nanstd(x, axis=0)
    # An unknown value counts as an average one, so it adds nothing (as in FraudModel).
    scaled = np.nan_to_num((x - averages) / spread, nan=0.0)
    fitted = LogisticRegression(C=1.0).fit(scaled, labels(parts.train))
    raw = FraudModel(
        version="",
        intercept=float(fitted.intercept_[0]),
        threshold=1.0,
        weights=dict(zip(names, map(float, fitted.coef_[0] / spread), strict=True)),
        averages=dict(zip(names, map(float, averages), strict=True)),
        typical_cost=typical,
    )
    return calibrate(raw, parts.choose)


def calibrate(model: FraudModel, claims: list[LabelledClaim]) -> FraudModel:
    """Platt scaling: stretch and shift the scores until they match how often fraud really
    happens. For a logistic regression this only multiplies the weights and moves the
    intercept, so the model file keeps its form."""
    logits = np.array(
        [[model.intercept + sum(model.contributions(c.facts).values())] for c in claims]
    )
    platt = LogisticRegression(C=1e6).fit(logits, labels(claims))
    slope, shift = float(platt.coef_[0][0]), float(platt.intercept_[0])
    return FraudModel(
        version=model.version,
        intercept=round(model.intercept * slope + shift, 4),
        threshold=model.threshold,
        weights={name: round(weight * slope, 4) for name, weight in model.weights.items()},
        averages={name: round(value, 4) for name, value in model.averages.items()},
        typical_cost=model.typical_cost,
    )


def choose_threshold(truth: Any, predicted: Any) -> float:
    """The threshold with the best F2 score, in steps of 0.01. F2 counts a missed fraud more
    than an unnecessary look by the specialist, which costs minutes."""
    steps = [round(0.05 + 0.01 * i, 2) for i in range(60)]
    return max(steps, key=lambda t: _f2(*precision_recall(truth, predicted, t)))


def _f2(precision: float, recall: float) -> float:
    return 5 * precision * recall / (4 * precision + recall) if precision + recall else 0.0


def precision_recall(truth: Any, predicted: Any, threshold: float) -> tuple[float, float]:
    # Compare the rounded score, because that is what the workflow does.
    referred = np.round(predicted, 2) >= threshold
    hits = int((referred & (truth == 1)).sum())
    return hits / max(int(referred.sum()), 1), hits / max(int(truth.sum()), 1)


def measure(model: FraudModel, claims: list[LabelledClaim]) -> dict[str, float]:
    truth, predicted = labels(claims), scores(model, claims)
    precision, recall = precision_recall(truth, predicted, model.threshold)
    referred = float((np.round(predicted, 2) >= model.threshold).mean())
    return {
        "pr_auc": round(float(average_precision_score(truth, predicted)), 4),
        "brier": round(float(brier_score_loss(truth, predicted)), 4),
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "referred": round(referred, 4),
    }


def calibration_table(model: FraudModel, claims: list[LabelledClaim]) -> list[dict[str, float]]:
    """Score bands next to how often fraud really happened in each band."""
    truth, predicted = labels(claims), scores(model, claims)
    edges = [0, 0.05, 0.1, 0.2, 0.4, 1.01]
    bands = []
    for low, high in zip(edges, edges[1:], strict=False):
        inside = (predicted >= low) & (predicted < high)
        if inside.any():
            bands.append(
                {
                    "from": low,
                    "to": min(high, 1.0),
                    "claims": int(inside.sum()),
                    "average_score": round(float(predicted[inside].mean()), 3),
                    "really_fraud": round(float(truth[inside].mean()), 3),
                }
            )
    return bands


def boosting_pr_auc(parts: Split, typical: dict[str, float]) -> float:
    """The challenger. Trained and judged on the same claims as the logistic regression."""
    _, x = table(parts.train, typical)
    _, x_choose = table(parts.choose, typical)
    challenger = HistGradientBoostingClassifier(
        max_iter=150, learning_rate=0.05, max_leaf_nodes=8, random_state=SEED
    ).fit(x, labels(parts.train))
    return float(
        average_precision_score(labels(parts.choose), challenger.predict_proba(x_choose)[:, 1])
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Train the fraud model")
    parser.add_argument("--write", action="store_true", help="replace the model in use")
    args = parser.parse_args(argv)

    parts = make_split()
    typical = usual_costs(parts.train)
    model = train_logistic(parts, typical)
    truth = labels(parts.choose)
    logistic = float(average_precision_score(truth, scores(model, parts.choose)))
    boosting = boosting_pr_auc(parts, typical)
    print(f"PR-AUC on the claims for choosing: logistic {logistic:.3f}, boosting {boosting:.3f}")
    if boosting > logistic + CLEARLY_BETTER:
        print("Gradient boosting is clearly better. Decide by hand: the worker reads only")
        print("logistic regression, because its reasons are exact. Nothing was written.")
        return 1

    threshold = choose_threshold(truth, scores(model, parts.choose))
    model = FraudModel(**{**vars(model), "threshold": threshold})
    metrics = measure(model, parts.held_out)
    current = FraudModel.load() if MODEL_FILE.exists() else None
    before = measure(current, parts.held_out)["pr_auc"] if current else None

    data = {
        "claims": COUNT,
        "seed": SEED,
        "fingerprint": fingerprint(all_claims(parts)),
    }
    version = version_of(model)
    model = FraudModel(**{**vars(model), "version": version})
    run_id = record(model, data, metrics, {"logistic": logistic, "boosting": boosting}, parts)
    print(f"Held-out claims: {metrics}, threshold {threshold}")
    for band in calibration_table(model, parts.held_out):
        print(f"  {band}")
    if before is not None:
        print(f"The model in use, on the same claims: PR-AUC {before}")
        if metrics["pr_auc"] < before - MAX_DROP:
            print(f"Refused: PR-AUC fell by more than {MAX_DROP}.")
            return 1
    if args.write:
        write(model, run_id, data, metrics)
        print(f"Wrote {MODEL_FILE.name}, version {version}")
    return 0


def version_of(model: FraudModel) -> str:
    """The first 8 hex digits of a hash over the model's numbers, like a prompt version. The
    same data and settings give the same version on every PC."""
    numbers = {name: value for name, value in vars(model).items() if name != "version"}
    return hashlib.sha256(json.dumps(numbers, sort_keys=True).encode()).hexdigest()[:8]


def record(
    model: FraudModel,
    data: dict[str, Any],
    metrics: dict[str, float],
    compared: dict[str, float],
    parts: Split,
) -> str:
    """One MLflow run with its data, settings and results, and one version in the registry."""
    os.environ.setdefault("MLFLOW_DISABLE_TELEMETRY", "true")  # nothing leaves this PC
    import mlflow

    STORE.mkdir(exist_ok=True)
    mlflow.set_tracking_uri(f"sqlite:///{(STORE / 'mlflow.db').as_posix()}")
    if mlflow.get_experiment_by_name(NAME) is None:
        mlflow.create_experiment(NAME, artifact_location=(STORE / "artifacts").as_uri())
    mlflow.set_experiment(NAME)
    with mlflow.start_run(run_name=model.version) as run:
        mlflow.log_params(
            {**data, "algorithm": "logistic regression", "threshold": model.threshold}
        )
        mlflow.log_metrics(metrics)
        mlflow.log_metrics({f"choose_pr_auc_{name}": value for name, value in compared.items()})
        mlflow.log_dict(vars(model), "model/fraud_model.json")
        mlflow.log_dict({"bands": calibration_table(model, parts.held_out)}, "calibration.json")
    client = mlflow.MlflowClient()
    if not client.search_registered_models(f"name = '{NAME}'"):
        client.create_registered_model(NAME, description="Fraud score for car claims")
    client.create_model_version(
        NAME,
        source=f"{run.info.artifact_uri}/model",
        run_id=run.info.run_id,
        tags={"version": model.version},
    )
    return str(run.info.run_id)


def write(model: FraudModel, run_id: str, data: dict[str, Any], metrics: dict[str, float]) -> None:
    content = {
        "version": model.version,
        "algorithm": "logistic regression",
        "threshold": model.threshold,
        "intercept": model.intercept,
        "features": {
            name: {"weight": weight, "average": model.averages[name]}
            for name, weight in model.weights.items()
        },
        "typical_cost": model.typical_cost,
        "trained_on": data,
        "held_out": metrics,
        "mlflow_run": run_id,
    }
    MODEL_FILE.write_text(json.dumps(content, indent=2) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    sys.exit(main())
