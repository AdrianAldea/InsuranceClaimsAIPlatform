# The fraud model

A model card: what the fraud model is for, how good it is, and what it must not be used for.

> **It has only ever seen invented claims.** It finds the patterns that were written into them.
> The results below prove that training, checking and using a model works here. They say
> nothing about real fraud, so do not use this score for a real customer.

## What it decides

One thing: whether a fraud specialist looks at a claim **before** the handler does. From a score
of **0.15** the specialist goes first. The model never rejects a claim, never changes an amount,
and its score is never shown to the customer. The person sees the score, the threshold, the
model version and up to three reasons.

## How a score is made

```mermaid
flowchart LR
    claim["Claim, policy,<br/>claim history"] --> features["8 numbers<br/>rules/fraud.py: features()"]
    features --> sum["each number × its weight,<br/>added up"]
    sum --> score["score 0 to 1<br/>= chance of fraud"]
    sum --> reasons["the biggest parts<br/>= the reasons"]
    score -- "0.15 or more" --> specialist["Fraud specialist first"]
    score -- "less" --> handler["Handler or team lead"]
```

It is a **logistic regression**: a weighted sum, turned into a chance. That is simple enough to run
in the worker without a machine learning library. `rules/fraud_model.json` holds the weights, and
`rules/fraud.py` multiplies and adds. In .NET terms, the JSON file is the trained `ITransformer`,
and the scoring code is about 20 lines.

| Fact | Raises the score when |
| --- | --- |
| `days_since_start` | the incident is soon after the **first** term started (a renewal does not count) |
| `earlier_claims` | there were other claims in the last 24 months |
| `days_to_report` | the claim came in late |
| `claimed_above_estimate` | the amount claimed is above the repair estimate |
| `cost_vs_typical` | the repair costs much more than usual for this kind of damage |
| `photo_before_incident`, `photo_reused`, `photo_mismatch` | the photo checks found something |

A fact that is not known adds nothing to the score. The model never gets a name, an address, a
nationality, a language, an age or the claim's text, and must not: they would only teach it
prejudice.

**The reasons are exact.** For a weighted sum, "weight × difference from the average" is the real
contribution of each fact. It equals the SHAP value that explanation tools estimate for more
complicated models.

## Training

```powershell
uv run --group ml python -m ml.fraud.train            # train, compare, record in MLflow
uv run --group ml python -m ml.fraud.train --write    # the same, and write rules/fraud_model.json
uv run --group ml mlflow ui --backend-store-uri sqlite:///mlruns/mlflow.db   # http://localhost:5000
```

1. `ml/fraud/invented.py` makes 10,000 claims, 8% of them fraud. It is hard on purpose: 30% of the
   frauds look exactly like honest claims, and 2% of the honest claims look like fraud.
2. 3,000 claims train the weights.
3. 2,000 other claims calibrate the score, so that 0.2 means "about 1 in 5", and choose the
   threshold: the best balance between frauds found and honest customers bothered.
4. **5,000 claims that no step above has seen** give the results below.
5. MLflow records the settings, the results and the model file of every training run in `mlruns/`.

A more complicated model (gradient boosting) was tried on the claims of step 3 and was not better:
PR-AUC 0.41 against 0.42.

## Results on the 5,000 held-out claims

| | Trained model | The rules it replaces |
| --- | --- | --- |
| PR-AUC (guessing gives 0.08) | **0.48** (0.43 to 0.53) | 0.26 |
| Frauds sent to the specialist | **61%** | 17% |
| Claims sent that really are fraud | 48% | 54% |
| Claims sent to the specialist | 9.2% | 2.3% |

About half of the customers it refers are honest. That is why a person looks, and why the
screen gives reasons instead of the word "fraud".

*PR-AUC* sums up how well frauds are ranked above honest claims. Plain accuracy would be useless
here: a model that never says "fraud" is right 92% of the time.

## What stops a worse model

`ml/fraud/check.py` runs in CI. It measures the committed file again on the held-out claims and fails
when the numbers in the file were edited by hand, when the invented claims changed without
training, or when PR-AUC is more than 0.05 below the model on main.

## Known limits

* Invented data, as said above.
* No check yet for unfair results between groups of customers. The plan has one in the
  production hardening phases, together with watching whether real claims drift away from the
  training data.
* `FRAUD_SCORE=rules` in `.env` brings the old hand-written rules back.
