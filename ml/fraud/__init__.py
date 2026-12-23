"""The fraud model: invented claims, training with MLflow, and the check that CI runs.

* ``invented.py``  makes the 5,000 invented claims.
* ``train.py``     trains, compares and records a model, and writes ``fraud_model.json``.
* ``check.py``     proves that the model file still gives the results written inside it.

How the model works and what it must not be used for: docs/fraud-model.md.
"""
