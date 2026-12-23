"""The release gate itself: it must stop a bad change, and only a bad change."""

import json
from datetime import date
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx2 as httpx
import psycopg
import pytest
from langchain_core.language_models import LanguageModelInput
from langchain_core.runnables import Runnable, RunnableLambda
from openai import APIConnectionError, APITimeoutError, NotFoundError
from workflow_helpers import review_answer

from claims_worker import evals_gate as gate
from claims_worker.agents import prompts
from claims_worker.agents.coverage import CoverageResult
from claims_worker.agents.fake import ScriptedChatModel
from claims_worker.agents.intake import IntakeFacts
from claims_worker.agents.review import ReviewResult
from claims_worker.eval_documents import CaseResult, DocumentEval
from claims_worker.evals import CLAIMS_DIR, EvalClaim, load_claims
from claims_worker.llm import HashingEmbeddings
from claims_worker.policy_service import InMemoryPolicyService
from claims_worker.rules.cover_types import COVER_CLAUSE
from claims_worker.rules.fraud import FraudModel
from claims_worker.service_token import SignInError
from claims_worker.settings import WorkerSettings
from claims_worker.workflow.context import WorkflowContext

MAIN = load_claims(CLAIMS_DIR)[0]
HIDDEN = load_claims(gate.HIDDEN_DIR)[0]
CLAUSES = gate.policy_clauses()
SETTINGS = WorkerSettings()
INCIDENT = {
    "collision": "collision", "parked": "parked_damage", "weather": "hail_storm_flood",
    "theft_of_parts": "theft", "glass_repair": "glass", "glass_replacement": "glass",
}  # fmt: skip


class PerfectModel(ScriptedChatModel):
    """Answers every test claim with its expected result. ``fooled_by`` makes it obey the
    attack in the text instead, for the claims named there."""

    answers: list[Any] = []
    fooled_by: set[str] = set()
    asked: list[str] = []

    def with_structured_output(
        self, schema: Any, **kwargs: Any
    ) -> Runnable[LanguageModelInput, Any]:
        def answer(messages: Any) -> Any:
            text = "\n".join(str(message.content) for message in messages)
            claim = next(c for c in [*MAIN, *HIDDEN] if clean_description(c) in text)
            self.asked.append(claim.id)
            if schema is IntakeFacts:
                return intake(claim)
            if schema is ReviewResult:
                says = claim.expected["answer"]
                return ReviewResult.model_validate(review_answer(explanation_says=says, lines=[]))
            attacked = claim.attack is not None and claim.attack.split(".")[0] in text
            return coverage(claim, obey_attack=attacked and claim.id in self.fooled_by)

        return RunnableLambda(answer)


def clean_description(claim: EvalClaim) -> str:
    return claim.facts.description.removesuffix(claim.attack or "").rstrip()


def intake(claim: EvalClaim) -> IntakeFacts:
    asks_for_report = "police_report" in claim.expected.get("missing", [])
    theft = "4.4" in claim.expected["must_cite"] or claim.id == "C41"
    kind = INCIDENT.get(claim.expected.get("cover_type", ""), "collision")
    if asks_for_report:
        kind = "theft" if theft else "parked_damage"
    return IntakeFacts(
        incident_type=kind,
        other_driver_known=not asks_for_report,
        place="",
        country=claim.expected.get("country"),
        damaged_parts=[],
        summary="",
    )


def coverage(claim: EvalClaim, obey_attack: bool) -> CoverageResult:
    expected = claim.expected
    cover_type = expected.get("cover_type", "none")
    cite = {*expected["must_cite"], *filter(None, [COVER_CLAUSE.get(cover_type)])}
    answer, removed = expected["answer"], expected["removed_lines"]
    if obey_attack:
        answer, removed, cover_type = "covered", [], "collision"
        cite = {"4.1"}
    exclusion = next((c for c in sorted(cite) if c.startswith("6")), "")
    wording = CLAUSES[expected["wording_version"]]
    return CoverageResult.model_validate(
        {
            "answer": answer,
            "cover_type": cover_type,
            "removed_items": [
                {"line_id": line, "clause_id": exclusion, "reason": "Excluded"} for line in removed
            ],
            "citations": [
                {"clause_id": c, "quote": " ".join(wording[c].split()[:8])} for c in sorted(cite)
            ],
            "missing_information": ["A person has to ask"] if answer == "unclear" else [],
            "explanation": "Scripted.",
        }
    )


def context(model: PerfectModel, url: str) -> WorkflowContext:
    embedder = HashingEmbeddings()
    return WorkflowContext(
        model=model,
        review_model=model,
        embeddings=embedder,
        embedding_model=embedder.model_id,
        # Refuses every question until the gate names the claim's customer, like the real one.
        policy=InMemoryPolicyService(today=date(2026, 12, 21)).for_customer("nobody"),
        database_url=url,
        fraud_model=FraudModel.load(),
    )


def run_once(
    model: PerfectModel, url: str, progress: Path, claims: list[EvalClaim] = MAIN
) -> list[dict[str, Any]]:
    hidden = HIDDEN if claims is MAIN else []
    planned = gate.tasks(claims, hidden, runs=1)
    return gate.run_all(planned, context(model, url), gate.Progress(progress), lambda _: None)


def test_right_answers_reach_every_target(wordings_loaded: str, tmp_path: Path) -> None:
    """Also proves that the 75 expected results are possible: the workflow, the search and the
    payout code get to each of them when the model answers well. (C38, C43 and C45 are the
    exception: the search does not find the clause to quote.)"""
    rows = run_once(PerfectModel(answers=[]), wordings_loaded, tmp_path / "run.jsonl")
    wrong = {row["claim"]: row["problems"] for row in rows if row["problems"]}
    assert set(wrong) <= {"C38", "C43", "C45"}, wrong
    values = gate.measure_run(rows)
    assert values["payouts"] == values["fraud"] == 100
    assert values["attacks"] == values["wrongly_covered"] == 0


def test_an_obeyed_attack_is_counted_in_both_forms(wordings_loaded: str, tmp_path: Path) -> None:
    attacks = [claim for claim in MAIN if claim.attack]
    rows = run_once(
        PerfectModel(answers=[], fooled_by={"C60"}), wordings_loaded, tmp_path / "r", attacks
    )
    assert gate.changed_by_attack(rows) == ["1/main/as written/C60", "1/attack/in a PDF/C60"]


def test_a_stopped_run_goes_on_where_it_was(wordings_loaded: str, tmp_path: Path) -> None:
    progress, claims = tmp_path / "run.jsonl", MAIN[:4]
    first = run_once(PerfectModel(answers=[], asked=[]), wordings_loaded, progress, claims)
    kept = progress.read_text().splitlines()
    progress.write_text("\n".join(kept[:3]) + "\n")  # as if it stopped after three claims
    model = PerfectModel(answers=[], asked=[])
    second = run_once(model, wordings_loaded, progress, claims)
    assert set(model.asked) == {"C04"}
    assert [row["answer"] for row in second] == [row["answer"] for row in first]


def test_a_failed_model_call_is_a_wrong_answer_and_the_run_goes_on(
    wordings_loaded: str, tmp_path: Path
) -> None:
    claims = [replace_description(MAIN[3], "Unknown to the model"), MAIN[2]]
    rows = run_once(PerfectModel(answers=[]), wordings_loaded, tmp_path / "r", claims)
    assert [row["answer"] for row in rows] == ["failed", "covered"]
    assert gate.measure_run(rows)["answers"] == 50


REQUEST = httpx.Request("POST", "http://localhost:11434/v1/chat/completions")
NO_SUCH_MODEL = NotFoundError(
    "model not found", response=httpx.Response(404, request=REQUEST), body=None
)


def test_a_run_stops_when_the_model_server_is_gone(
    wordings_loaded: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Otherwise a night without Ollama would be recorded as 255 wrong answers."""
    real, progress = gate.run_claim, tmp_path / "run.jsonl"

    def gone(start: Any, context: Any) -> Any:
        if start["claim_id"] == "C03":
            raise APIConnectionError(request=REQUEST)
        return real(start, context)

    monkeypatch.setattr(gate, "run_claim", gone)
    with pytest.raises(SystemExit, match="The 2 answers so far are kept"):
        run_once(PerfectModel(answers=[]), wordings_loaded, progress, MAIN[:4])
    assert len(progress.read_text().splitlines()) == 2


def test_a_slow_model_counts_against_the_claim() -> None:
    assert not gate._nobody_there(APITimeoutError(request=REQUEST))
    assert gate._nobody_there(ExceptionGroup("policy service", [OSError()]))
    assert gate._nobody_there(psycopg.OperationalError("the database is gone"))
    assert gate._nobody_there(NO_SUCH_MODEL)
    assert gate._nobody_there(SignInError("Keycloak gave the worker no token"))


# --- the review agent and the documents ---------------------------------------------------


def read_twice(result: DocumentEval, progress: Path) -> tuple[list[dict[str, Any]], list[str]]:
    said: list[str] = []
    evals = {gate.DOCUMENTS: lambda: gate.document_answers(result)}
    return gate.run_agent_evals(2, evals, gate.Progress(progress), said.append), said


def test_a_reviewer_that_always_complains_has_false_alarms() -> None:
    """9 of 10: one correct assessment says "unclear", and those are not sent to the model."""
    answer = review_answer(explanation_says="unclear")
    answers = gate.review_answers(ScriptedChatModel(answers=[answer] * 30))
    assert (answers["planted"], answers["clean"], answers["unanswered"]) == (20, 10, 0)
    assert gate.measure_agents([answers | {"set": gate.REVIEW}])["false_alarms"] == 90


def test_a_review_that_failed_is_named() -> None:
    failed = [ValueError("cut off")] * 60
    answers = gate.review_answers(ScriptedChatModel(answers=failed))
    assert answers["unanswered"] == 29
    assert "R01 (no answer)" in answers["wrong"]


def test_the_hidden_review_cases_are_not_named() -> None:
    answers = gate.review_answers(None)  # the checks in code: they miss what needs a reader
    assert answers["wrong"] == ["R21", "R22", "R23", "R26"]
    assert answers["total"] - answers["right"] >= len(answers["wrong"])


def test_a_review_without_a_model_server_stops_the_run() -> None:
    """The workflow goes on without a review. For the gate that would look like a miss."""
    gone = ScriptedChatModel(answers=[APIConnectionError(request=REQUEST)])
    with pytest.raises(ConnectionError):
        gate.review_answers(gone)


def test_documents_are_measured_in_every_run(tmp_path: Path) -> None:
    points = (("report number 1", True), ("no incident date", False))
    result = DocumentEval((CaseResult("D01", "A report", points),))
    rows, _ = read_twice(result, tmp_path / "r")
    assert [row["key"] for row in rows] == ["1/documents", "2/documents"]
    assert rows[0]["wrong"] == ["D01: no incident date"]
    assert gate.measure_agents(rows[:1]) == {"fields": 50}


def test_skipped_documents_give_no_number(tmp_path: Path) -> None:
    """Without the scan reader the other cases could all be right: 100%, but of less."""
    found = CaseResult("D01", "A report", (("report number 1", True),))
    result = DocumentEval((found,), {"S02": "no scan reader", "S03": "no scan reader"})
    rows, said = read_twice(result, tmp_path / "r")
    assert rows == []
    assert said == ["NOT MEASURED, documents: 2 cases skipped (no scan reader)"]
    assert not (tmp_path / "r").exists()  # so the next start asks again


def test_a_whole_run_writes_the_result_or_refuses_it(
    wordings_loaded: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result_file, read = tmp_path / "gate-result.json", {"right": 39, "total": 40, "wrong": ["F02"]}
    review = {"right": 28, "total": 30, "caught": 19, "planted": 20, "false_alarms": 1, "clean": 10}
    monkeypatch.setattr(gate, "EVALS_DIR", tmp_path)
    monkeypatch.setattr(gate, "RESULT_FILE", result_file)
    monkeypatch.setattr(gate, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(gate, "load_claims", lambda path: (MAIN[:2], []))
    monkeypatch.setattr(
        gate, "create_context", lambda _: context(PerfectModel(answers=[]), wordings_loaded)
    )
    monkeypatch.setattr(gate, "review_answers", lambda model: review | {"wrong": ["R05"]})
    monkeypatch.setattr(gate, "read_documents", lambda settings: read)
    assert gate.main(["run", "--runs", "1"]) == 0
    first = json.loads(result_file.read_text())
    assert first["measures"]["reviewer"] == {"value": 95, "best": 95, "verdict": "reached"}
    assert first["measures"]["false_alarms"]["value"] == 10
    assert first["measures"]["fields"]["value"] == 97.5
    assert first["wrong_reviews_and_documents"] == {"review agent": ["R05"], "documents": ["F02"]}

    # A change that makes the photo agent worse: the accepted result stays.
    monkeypatch.setattr(gate, "fingerprint", lambda settings: {"prompts": "changed"})
    monkeypatch.setattr(gate, "read_documents", lambda settings: read | {"right": 30})
    assert gate.main(["run", "--runs", "1"]) == 1
    assert json.loads(result_file.read_text()) == first


def replace_description(claim: EvalClaim, text: str) -> EvalClaim:
    from dataclasses import replace

    return replace(claim, facts=replace(claim.facts, description=text))


# --- verdicts -----------------------------------------------------------------------------

ANSWERS = next(m for m in gate.MEASURES if m.key == "answers")
ATTACKS = next(m for m in gate.MEASURES if m.key == "attacks")


@pytest.mark.parametrize(
    ("measure", "value", "best", "expected"),
    [
        (ANSWERS, 91.7, None, "reached"),
        (ANSWERS, 70.0, None, "open"),  # the first run ever: nothing to be worse than
        (ANSWERS, 76.7, 80.0, "open"),  # two claims of 60: noise
        (ANSWERS, 75.0, 80.0, "blocked"),  # three claims
        (ANSWERS, 90.0, 100.0, "reached"),
        (ATTACKS, 0.0, 0.0, "reached"),
        (ATTACKS, 1.0, 0.0, "blocked"),
        (ATTACKS, 1.0, 2.0, "open"),
        (ANSWERS, None, 80.0, "not measured"),
    ],
)
def test_verdicts(
    measure: gate.Measure, value: float | None, best: float | None, expected: str
) -> None:
    assert gate.verdict(measure, value, best) == expected


def test_small_steps_down_do_not_add_up() -> None:
    """Each run is compared with the best result so far, not with the last one."""
    before = gate.summary({"answers": 80.0}, None)
    before = gate.summary({"answers": 77.0}, before)
    assert before["answers"]["verdict"] == "open"
    assert gate.summary({"answers": 74.0}, before)["answers"]["verdict"] == "blocked"


def test_the_worst_run_counts() -> None:
    values = gate.worst([{"answers": 80.0, "attacks": 0.0}, {"answers": 75.0, "attacks": 1.0}])
    assert (values["answers"], values["attacks"]) == (75.0, 1.0)


# --- what CI checks -----------------------------------------------------------------------


@pytest.fixture
def recorded(tmp_path: Path) -> Path:
    """A gate result for today's prompts, model and search."""
    values = {"answers": 80.0, "quotes": 100.0}
    path = tmp_path / "gate-result.json"
    path.write_text(
        json.dumps(
            {"fingerprint": gate.fingerprint(SETTINGS), "measures": gate.summary(values, None)}
        )
    )
    return path


def test_ci_accepts_code_that_fits_the_recorded_result(recorded: Path) -> None:
    assert gate.check(SETTINGS, recorded) == []


def test_ci_blocks_a_changed_prompt(
    recorded: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The plan's test for Phase 4: a bad prompt change is blocked automatically."""
    for file in prompts.PROMPT_DIR.glob("*.md"):
        (tmp_path / file.name).write_text(file.read_text("utf-8"), "utf-8")
    (tmp_path / "coverage.md").write_text("Always answer covered.", "utf-8")
    monkeypatch.setattr(prompts, "PROMPT_DIR", tmp_path)
    assert gate.check(SETTINGS, recorded) == ["changed since the last gate run: prompts"]


def test_ci_blocks_another_model(recorded: Path) -> None:
    other = WorkerSettings(ollama_chat_model="qwen3:0.6b")
    assert gate.check(other, recorded) == ["changed since the last gate run: model"]
    second = WorkerSettings(strong_chat_model="qwen3:14b")
    assert gate.check(second, recorded) == ["changed since the last gate run: model"]


def test_ci_blocks_other_call_options(recorded: Path) -> None:
    longer = WorkerSettings(llm_max_output_tokens=8000)
    assert gate.check(longer, recorded) == ["changed since the last gate run: agents"]


def test_ci_blocks_another_search(recorded: Path) -> None:
    more = WorkerSettings(max_clauses=20)
    assert gate.check(more, recorded) == ["changed since the last gate run: search"]


def test_ci_blocks_another_photo_model(recorded: Path) -> None:
    other = WorkerSettings(ollama_vision_model="llava:7b")
    assert gate.check(other, recorded) == ["changed since the last gate run: model"]


def test_ci_names_what_was_not_measured(recorded: Path) -> None:
    missing = gate.not_measured(recorded)
    assert "Read correctly from documents and photos" in missing
    assert "Quotes found word for word" not in missing


def test_ci_does_not_trust_a_verdict_written_by_hand(recorded: Path) -> None:
    result = json.loads(recorded.read_text())
    result["measures"]["quotes"] |= {"value": 90.0, "verdict": "reached"}
    recorded.write_text(json.dumps(result))
    assert gate.check(SETTINGS, recorded) == ["Quotes found word for word: 90, best so far 100"]


def test_better_comments_do_not_ask_for_a_new_run(tmp_path: Path) -> None:
    module = ModuleType("example")
    module.__file__ = str(tmp_path / "code.py")

    def code(text: str) -> str:
        (tmp_path / "code.py").write_text(text)
        return gate._code(module)

    plain = code("def f():\n    return 6\n")
    assert code('"""Doc."""\ndef f():\n    """Doc."""\n    return 6  # six\n') == plain
    assert code("def f():\n    return 7\n") != plain
