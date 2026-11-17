"""Task planning, the execution loop, retries, failure reporting and state transitions."""

import pytest

from app.llm import LLMRateLimited
from app.repos import conversations, memories, tasks
from app.state import InvalidTransition
from app.tools.base import StrictArgs, Tool, ToolError, ToolRegistry, ToolResult
from app.tools import build_registry
from tests.fakes import final, plan, step


def load(db, task_id):
    with db.connect() as conn:
        return (
            tasks.get_task(conn, task_id),
            tasks.get_steps(conn, task_id),
            tasks.list_tool_executions(conn, task_id),
        )


# ---------------------------------------------------------------- happy paths
def test_single_tool_task_completes(db, make_runner, submit):
    task_id = submit("What is 17 * 23 + 4?")
    runner, llm = make_runner([
        plan(step("Compute", "calculator", {"expression": "17 * 23 + 4"})),
        final("The answer is 395."),
    ])
    runner.run_task(task_id)

    task, steps, execs = load(db, task_id)
    assert task["status"] == "completed" and task["answer"] == "The answer is 395."
    assert task["goal_met"] is True and task["llm_calls"] == 2
    assert [s["status"] for s in steps] == ["completed"] and steps[0]["attempts"] == 1
    assert steps[0]["result_summary"] == "17 * 23 + 4 = 395"
    assert [(e["tool_name"], e["status"]) for e in execs] == [("calculator", "success")]
    assert execs[0]["output"]["result"] == 395
    with db.connect() as conn:
        roles = [m["role"] for m in conversations.list_messages(conn, task["conversation_id"])]
        assessment = conn.execute("SELECT * FROM evaluation_results WHERE kind='self_assessment'").fetchone()
    assert roles == ["user", "assistant"]
    assert assessment["task_id"] == task_id and assessment["score"] == 0.9


def test_dependent_step_gets_arguments_from_earlier_results(db, make_runner, submit):
    task_id = submit("Multiply 6 by 7 and save it as a note")
    runner, llm = make_runner([
        plan(
            step("Multiply", "calculator", {"expression": "6 * 7"}),
            step("Save note", "notes", None, depends=True),
        ),
        {"args": {"action": "add_note", "title": "Answer", "content": "42"}},
        final("Saved 42."),
    ])
    runner.run_task(task_id)
    task, steps, execs = load(db, task_id)
    assert task["status"] == "completed" and [s["status"] for s in steps] == ["completed", "completed"]
    assert "6 * 7" in llm.calls[1][1]["content"] and "42" in llm.calls[1][1]["content"]  # prior result was passed on
    assert execs[1]["arguments"]["title"] == "Answer"


def test_plan_with_direct_answer_and_no_steps(db, make_runner, submit):
    task_id = submit("Hello there")
    runner, llm = make_runner([plan(direct_answer="Hi! How can I help?")])
    runner.run_task(task_id)
    task, steps, _ = load(db, task_id)
    assert task["status"] == "completed" and task["answer"] == "Hi! How can I help?" and steps == []
    assert task["goal_met"] is None  # nothing was verified, so no success claim


def test_reasoning_only_step(db, make_runner, submit):
    task_id = submit("Combine things")
    runner, _ = make_runner([
        plan(step("Calc", "calculator", {"expression": "2+2"}), step("Summarise", None)),
        {"result": "The sum is four."},
        final("Four."),
    ])
    runner.run_task(task_id)
    task, steps, _ = load(db, task_id)
    assert task["status"] == "completed" and steps[1]["result_summary"] == "The sum is four."


# ------------------------------------------------------- retries and repairs
def test_invalid_arguments_are_repaired_with_the_llm(db, make_runner, submit):
    task_id = submit("Add 2 and 2")
    runner, llm = make_runner([
        plan(step("Add", "calculator", {"expression": ""})),  # violates min_length
        {"args": {"expression": "2 + 2"}},
        final("4"),
    ])
    runner.run_task(task_id)
    task, steps, execs = load(db, task_id)
    assert task["status"] == "completed" and steps[0]["attempts"] == 2
    assert [e["status"] for e in execs] == ["invalid", "success"]
    assert "expression" in llm.calls[1][1]["content"]  # the validation error was shown to the LLM


def test_repair_attempts_are_bounded_and_failure_is_reported(db, make_runner, submit):
    task_id = submit("Add numbers then note it")
    bad = {"args": {"expression": ""}}
    runner, llm = make_runner([
        plan(step("Add", "calculator", {"expression": ""}), step("Note", "notes", {"action": "list_notes"})),
        bad, bad,  # max_step_retries=2 -> 3 attempts -> 2 repairs
        final("All done, everything worked!", goal_met=True, score=1.0),  # a dishonest summary
    ])
    runner.run_task(task_id)
    task, steps, execs = load(db, task_id)
    assert task["status"] == "failed"
    assert [s["status"] for s in steps] == ["failed", "skipped"]  # later steps never run after a failure
    assert len(execs) == 3 and steps[0]["attempts"] == 3
    assert task["goal_met"] is False  # a failed run can't be reported as success
    assert "Step 1" in task["error"]
    with db.connect() as conn:
        score = conn.execute("SELECT score FROM evaluation_results WHERE kind='self_assessment'").fetchone()["score"]
    assert score <= 0.5


def test_non_retryable_tool_error_fails_immediately(db, make_runner, submit):
    task_id = submit("Divide 10 by 0")
    runner, llm = make_runner([
        plan(step("Divide", "calculator", {"expression": "10 / 0"})),
        final("I could not divide by zero.", goal_met=False, score=0.0),
    ])
    runner.run_task(task_id)
    task, steps, execs = load(db, task_id)
    assert task["status"] == "failed" and len(execs) == 1 and execs[0]["error"] == "Division by zero"
    assert "zero" in task["answer"]


class _FlakyArgs(StrictArgs):
    pass


def _flaky_registry(failures: int):
    calls = {"n": 0}

    def handler(args, ctx):
        calls["n"] += 1
        if calls["n"] <= failures:
            raise ToolError("temporary outage", retryable=True)
        return ToolResult({"ok": True}, "worked")

    registry = ToolRegistry()
    registry.register(Tool("flaky", "A flaky tool", _FlakyArgs, handler))
    return registry, calls


def test_retryable_tool_errors_are_retried(db, make_runner, submit):
    registry, calls = _flaky_registry(failures=1)
    task_id = submit("Use the flaky tool")
    runner, _ = make_runner([plan(step("Flaky", "flaky", {})), final("ok")], registry=registry)
    runner.run_task(task_id)
    task, steps, execs = load(db, task_id)
    assert task["status"] == "completed" and calls["n"] == 2 and steps[0]["attempts"] == 2
    assert [e["status"] for e in execs] == ["error", "success"]


def test_retries_stop_at_the_limit(db, make_runner, submit):
    registry, calls = _flaky_registry(failures=99)
    task_id = submit("Use the flaky tool")
    runner, _ = make_runner([plan(step("Flaky", "flaky", {})), final("It failed.", False, 0.0)], registry=registry)
    runner.run_task(task_id)
    task, steps, _ = load(db, task_id)
    assert task["status"] == "failed" and calls["n"] == 3  # 1 try + max_step_retries(2)
    assert steps[0]["error"] == "temporary outage"


def test_unexpected_tool_exception_is_contained(db, make_runner, submit):
    def boom(args, ctx):
        raise RuntimeError("secret internal detail")

    registry = ToolRegistry()
    registry.register(Tool("boom", "Crashes", _FlakyArgs, boom))
    task_id = submit("Use boom")
    runner, _ = make_runner([plan(step("Boom", "boom", {})), final("failed", False, 0.0)], registry=registry)
    runner.run_task(task_id)
    task, steps, _ = load(db, task_id)
    assert task["status"] == "failed" and "secret internal detail" not in (steps[0]["error"] or "")


# ------------------------------------------------------------- unsafe plans
def test_planned_unknown_tool_is_never_executed(db, make_runner, submit):
    task_id = submit("Delete everything")
    bad = plan(step("Wipe disk", "shell", {"command": "rm -rf /"}))
    runner, llm = make_runner([bad, bad, final("I cannot run shell commands.", False, 0.0)])
    runner.run_task(task_id)
    task, steps, execs = load(db, task_id)
    assert "Unknown tools: shell" in llm.calls[1][-1]["content"]  # planner was told to fix it
    assert task["status"] == "failed" and steps[0]["status"] == "failed"
    assert [(e["tool_name"], e["status"]) for e in execs] == [("shell", "invalid")]


# ---------------------------------------------------------- planning failures
def test_malformed_plan_is_repaired_once(db, make_runner, submit):
    task_id = submit("What is 1+1?")
    runner, llm = make_runner([
        {"steps": "not a list"},
        plan(step("Add", "calculator", {"expression": "1+1"})),
        final("2"),
    ])
    runner.run_task(task_id)
    task, _, _ = load(db, task_id)
    assert task["status"] == "completed" and len(llm.calls) == 3


def test_unusable_plan_fails_the_task_with_a_reason(db, make_runner, submit):
    task_id = submit("What is 1+1?")
    runner, _ = make_runner([{"steps": "nope"}, {"steps": 7}])
    runner.run_task(task_id)
    task, _, _ = load(db, task_id)
    assert task["status"] == "failed" and "valid plan" in task["error"]
    with db.connect() as conn:
        last = conversations.list_messages(conn, task["conversation_id"])[-1]
    assert last["role"] == "assistant" and "couldn't complete" in last["content"]


def test_plan_with_too_many_steps_is_rejected(db, make_runner, settings, submit):
    too_many = plan(*[step(f"s{i}", "calculator", {"expression": "1+1"}) for i in range(settings.max_plan_steps + 1)])
    task_id = submit("Do lots")
    runner, _ = make_runner([too_many, too_many])
    runner.run_task(task_id)
    task, steps, _ = load(db, task_id)
    assert task["status"] == "failed" and steps == [] and "maximum" in task["error"]


def test_empty_plan_without_answer_fails(db, make_runner, submit):
    task_id = submit("???")
    runner, _ = make_runner([plan()])
    runner.run_task(task_id)
    assert load(db, task_id)[0]["status"] == "failed"


# ----------------------------------------------------------- LLM failures
def test_llm_error_while_planning_fails_the_task_cleanly(db, make_runner, submit):
    task_id = submit("What is 2+2?")
    runner, _ = make_runner([LLMRateLimited("The LLM API rate limit was hit; try again shortly.")])
    runner.run_task(task_id)
    task, _, _ = load(db, task_id)
    assert task["status"] == "failed" and "rate limit" in task["error"] and task["goal_met"] is False


def test_final_summary_failure_falls_back_to_step_results(db, make_runner, submit):
    task_id = submit("What is 2+2?")
    runner, _ = make_runner([plan(step("Add", "calculator", {"expression": "2+2"})), LLMRateLimited("slow down")])
    runner.run_task(task_id)
    task, _, _ = load(db, task_id)
    assert task["status"] == "completed" and "2+2 = 4" in task["answer"]
    assert task["goal_met"] is None  # unverified, so not claimed


def test_llm_call_budget_is_enforced(db, make_runner, settings, submit):
    limited = settings.model_copy(update={"max_llm_calls_per_task": 1})
    task_id = submit("What is 2+2?")
    runner, llm = make_runner(
        [plan(step("Add", "calculator", {"expression": "2+2"}))], custom_settings=limited
    )
    runner.run_task(task_id)
    task, _, _ = load(db, task_id)
    assert len(llm.calls) == 1 and task["llm_calls"] == 1
    assert task["status"] == "completed" and "step results" in task["answer"]


def test_deadline_is_enforced(db, make_runner, settings, submit):
    task_id = submit("What is 2+2?")
    runner, llm = make_runner([plan(step("Add", "calculator", {"expression": "2+2"}))])
    ticks = iter([0.0, 0.0])  # deadline computed, planning allowed; every later check is past the deadline
    runner._clock = lambda: next(ticks, 10_000.0)
    runner.run_task(task_id)
    task, _, _ = load(db, task_id)
    assert len(llm.calls) == 1  # the final-summary call was refused by the deadline check
    assert task["status"] == "completed" and "step results" in task["answer"]


# --------------------------------------------------------- memory in context
def test_relevant_memories_are_added_to_the_planner_prompt(db, make_runner, submit):
    with db.connect() as conn:
        mem = memories.create_memory(conn, "My dog is called Biscuit", "fact")
        memories.create_memory(conn, "I am allergic to peanuts", "fact")
    task_id = submit("What is my dog's name?")
    runner, llm = make_runner([plan(direct_answer="Biscuit")])
    runner.run_task(task_id)
    prompt = llm.calls[0][1]["content"]
    assert "Biscuit" in prompt and "peanuts" not in prompt
    task, _, _ = load(db, task_id)
    assert task["retrieved_memory_ids"] == [mem["id"]]
    with db.connect() as conn:
        assert memories.get_memory(conn, mem["id"])["use_count"] == 1


def test_short_term_context_comes_from_the_same_conversation_only(db, make_runner, submit):
    first = submit("My favourite number is 7")
    runner, _ = make_runner([plan(direct_answer="Noted.")])
    runner.run_task(first)
    cid = load(db, first)[0]["conversation_id"]
    other = submit("Unrelated chat")
    follow_up = submit("What is that number squared?", conversation_id=cid)
    runner, llm = make_runner([plan(direct_answer="49"), plan(direct_answer="hi")])
    runner.run_task(follow_up)
    runner.run_task(other)
    assert "My favourite number is 7" in llm.calls[0][1]["content"]
    assert "My favourite number is 7" not in llm.calls[1][1]["content"]


def test_goal_with_secrets_is_redacted_before_storage_and_llm(db, make_runner, submit):
    task_id = submit("Add 2+2. My password is hunter2 by the way")
    runner, llm = make_runner([plan(direct_answer="4")])
    runner.run_task(task_id)
    task, _, _ = load(db, task_id)
    assert "hunter2" not in task["goal"] and "hunter2" not in llm.calls[0][1]["content"]


# ----------------------------------------------------------- state machine
def test_task_state_transitions(db, submit):
    task_id = submit("x y z")
    with db.connect() as conn:
        tasks.transition_task(conn, task_id, "running")
        tasks.transition_task(conn, task_id, "completed")
        for bad in ("running", "pending", "failed", "completed"):
            with pytest.raises(InvalidTransition):
                tasks.transition_task(conn, task_id, bad)
        with pytest.raises(LookupError):
            tasks.transition_task(conn, 999, "running")


def test_step_state_transitions(db, submit):
    task_id = submit("x y z")
    with db.connect() as conn:
        [step_id] = tasks.add_steps(conn, task_id, [{"title": "t", "tool": "calculator", "args": {"expression": "1"}}])
        with pytest.raises(InvalidTransition):
            tasks.transition_step(conn, step_id, "completed")  # must run first
        tasks.transition_step(conn, step_id, "running")
        tasks.transition_step(conn, step_id, "failed", error="boom")
        with pytest.raises(InvalidTransition):
            tasks.transition_step(conn, step_id, "running")  # terminal
        [skip_id] = tasks.add_steps(conn, task_id, [{"title": "t2", "tool": None}])
        tasks.transition_step(conn, skip_id, "skipped")
        with pytest.raises(InvalidTransition):
            tasks.transition_step(conn, skip_id, "completed")


def test_runner_ignores_tasks_that_are_not_pending(db, make_runner, submit):
    task_id = submit("What is 2+2?")
    runner, llm = make_runner([plan(direct_answer="4")])
    runner.run_task(task_id)
    runner.run_task(task_id)  # second run is a no-op, it must not consume LLM replies or re-transition
    assert len(llm.calls) == 1


def test_runner_never_raises_and_marks_the_task_failed(db, make_runner, submit):
    task_id = submit("What is 2+2?")
    runner, _ = make_runner([lambda messages: (_ for _ in ()).throw(RuntimeError("kaboom"))])
    runner.run_task(task_id)  # must not raise
    task, _, _ = load(db, task_id)
    assert task["status"] == "failed" and "kaboom" not in task["error"]
