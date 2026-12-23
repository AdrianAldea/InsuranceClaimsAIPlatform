"""The fraud model's gate: a changed or worse model file must not get through.

uv run --group ml pytest ml
"""

import json
from pathlib import Path
from typing import Any

import pytest

from claims_worker.rules.fraud import MODEL_FILE, FraudModel
from ml.fraud.check import problems
from ml.fraud.invented import make_claims
from ml.fraud.train import version_of


def changed(tmp_path: Path, **changes: Any) -> Path:
    """A copy of the model file with some top-level values replaced."""
    path = tmp_path / "model.json"
    path.write_text(json.dumps({**json.loads(MODEL_FILE.read_text()), **changes}))
    return path


def test_the_model_in_use_passes() -> None:
    assert problems(MODEL_FILE, before_file=MODEL_FILE) == []


def test_a_number_changed_by_hand_is_refused(tmp_path: Path) -> None:
    [problem, *_] = problems(changed(tmp_path, threshold=0.9))
    assert "changed after training" in problem


def test_a_clearly_worse_model_is_refused(tmp_path: Path) -> None:
    # A model that looks only at the number of earlier claims.
    features = json.loads(MODEL_FILE.read_text())["features"]
    for name, feature in features.items():
        feature["weight"] = feature["weight"] if name == "earlier_claims" else 0.0
    worse = changed(tmp_path, features=features)
    worse = changed(tmp_path, features=features, version=version_of(FraudModel.load(worse)))
    found = problems(worse, before_file=MODEL_FILE)
    assert any("PR-AUC fell" in problem for problem in found)


def test_the_same_seed_makes_the_same_claims() -> None:
    assert make_claims(50) == make_claims(50)
    assert make_claims(50) != make_claims(50, seed=1)


def test_about_eight_percent_are_fraud() -> None:
    claims = make_claims()
    assert sum(c.fraud for c in claims) / len(claims) == pytest.approx(0.08, abs=0.01)
