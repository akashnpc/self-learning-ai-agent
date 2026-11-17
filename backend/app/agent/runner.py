"""The agent loop: plan -> execute each step with tools (validate, retry, repair) -> final answer.

Design points:
  * Every LLM reply is validated (Pydantic / tool schemas) before use.
  * Tool arguments are validated by the registry; invalid arguments are sent
    back to the LLM once per attempt with the error message, up to the retry limit.
  * Only transient tool errors (ToolError.retryable) are retried unchanged.
  * A failed step marks the remaining steps as skipped, and the final answer is
    forced to report failure: a failed run can never be reported as success.
  * Hard limits: steps per plan, attempts per step, LLM calls per task, wall-clock time.
"""

import logging
import time
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from app.agent import prompts
from app.agent.schemas import Plan
from app.config import Settings
from app.db import Database
from app.llm import LLMClient, LLMError
from app.repos import conversations, memories, stats, tasks
from app.repos.common import dumps, now
from app.security import redact
from app.tools.base import (
    ToolContext, ToolError, ToolRegistry, ToolResult, ToolValidationError, UnknownToolError,
)
from app.tools.knowledge_base import KnowledgeBase

logger = logging.getLogger(__name__)

SUMMARY_LIMIT = 1000


class PlanError(Exception):
    """The planner could not produce a usable plan."""


class RunLimitExceeded(Exception):
    """LLM-call budget or wall-clock limit for one task was reached."""


@dataclass
class Run:
    task_id: int
    goal: str
    deadline: float
    llm_calls: int = 0
    ctx: ToolContext | None = None


@dataclass
class Outcome:
    position: int
    title: str
    tool: str | None
    status: str  # completed | failed | skipped
    summary: str = ""
    output: Any = None
    error: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()


class AgentRunner:
    def __init__(
        self,
        db: Database,
        llm: LLMClient,
        registry: ToolRegistry,
        settings: Settings,
        knowledge_base: KnowledgeBase,
        sleep=time.sleep,
        clock=time.monotonic,
    ):
        self.db, self.llm, self.registry, self.settings = db, llm, registry, settings
        self.knowledge_base = knowledge_base
        self._sleep, self._clock = sleep, clock

    # ------------------------------------------------------------------ entry
    def run_task(self, task_id: int) -> None:
        """Run a pending task to a terminal state. Never raises."""
        try:
            self._run(task_id)
        except Exception:
            logger.exception("task %s crashed", task_id)
            self._force_fail(task_id, "An internal error occurred while running this task.")

    def _run(self, task_id: int) -> None:
        with self.db.connect() as conn:
            task = tasks.get_task(conn, task_id)
            if task is None or task["status"] != "pending":
                return
            tasks.transition_task(conn, task_id, "running", started_at=now())
            retrieved = memories.retrieve(conn, task["goal"], limit=5)
            ids = [m["id"] for m in retrieved]
            tasks.update_task(conn, task_id, retrieved_memory_ids=ids)
            memories.mark_used(conn, ids)
            history = conversations.recent_messages(conn, task["conversation_id"], task_id)
            hints = stats.tool_hints(conn)
            conversation_id = task["conversation_id"]

        run = Run(task_id, task["goal"], self._clock() + self.settings.task_timeout_seconds)
        run.ctx = ToolContext(
            db=self.db, settings=self.settings, task_id=task_id, goal=task["goal"],
            extras={"knowledge_base": self.knowledge_base},
        )
        logger.info("task %s started (%d memories, %d history msgs)", task_id, len(retrieved), len(history))

        try:
            plan = self._plan(run, retrieved, history, hints)
        except (LLMError, PlanError, RunLimitExceeded) as exc:
            self._fail(run, conversation_id, str(exc) or exc.__class__.__name__)
            return

        if not plan.steps:
            if plan.direct_answer and plan.direct_answer.strip():
                self._finish(run, conversation_id, "completed", plan.direct_answer.strip(), None, None, None)
            else:
                self._fail(run, conversation_id, "The planner produced neither steps nor an answer.")
            return

        with self.db.connect() as conn:
            tasks.add_steps(conn, task_id, [s.model_dump() for s in plan.steps])
            steps = tasks.get_steps(conn, task_id)

        outcomes: list[Outcome] = []
        prior: list[dict[str, Any]] = []
        failed = False
        for step in steps:
            if failed:
                with self.db.connect() as conn:
                    tasks.transition_step(
                        conn, step["id"], "skipped", error="Skipped because an earlier step failed",
                        finished_at=now(),
                    )
                outcomes.append(Outcome(step["position"], step["title"], step["tool_name"], "skipped",
                                        error="Skipped because an earlier step failed"))
                continue
            with self.db.connect() as conn:
                tasks.transition_step(conn, step["id"], "running", started_at=now())
            outcome = self._execute_step(run, step, prior)
            with self.db.connect() as conn:
                tasks.transition_step(
                    conn, step["id"], outcome.status,
                    result_summary=outcome.summary[:SUMMARY_LIMIT] or None,
                    error=outcome.error, finished_at=now(),
                )
            outcomes.append(outcome)
            if outcome.status == "completed":
                prior.append(outcome.as_dict())
            else:
                failed = True

        self._conclude(run, conversation_id, outcomes)

    # --------------------------------------------------------------- LLM calls
    def _llm(self, run: Run, messages: list[dict[str, str]]) -> dict[str, Any]:
        if run.llm_calls >= self.settings.max_llm_calls_per_task:
            raise RunLimitExceeded("The LLM call limit for this task was reached.")
        if self._clock() > run.deadline:
            raise RunLimitExceeded("The time limit for this task was reached.")
        run.llm_calls += 1
        return self.llm.chat_json(messages)

    def _plan(self, run: Run, retrieved, history, hints) -> Plan:
        max_steps = self.settings.max_plan_steps
        messages = prompts.plan_messages(
            run.goal, self.registry.catalog(), retrieved, history, hints, max_steps
        )
        problem = ""
        for attempt in range(2):  # one repair attempt
            reply = self._llm(run, messages)
            try:
                plan = Plan.model_validate(reply)
                problem = ""
                if len(plan.steps) > max_steps:
                    problem = f"The plan has {len(plan.steps)} steps; the maximum is {max_steps}."
                else:
                    unknown = sorted({s.tool for s in plan.steps if s.tool and s.tool not in self.registry.names()})
                    if unknown:
                        problem = f"Unknown tools: {', '.join(unknown)}. Use only: {', '.join(self.registry.names())}."
            except ValidationError as err:
                plan, problem = None, "The plan did not match the required JSON shape: " + "; ".join(
                    f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in err.errors()[:5]
                )
            if not problem:
                return plan  # type: ignore[return-value]
            if attempt == 0:
                messages = messages + [
                    {"role": "assistant", "content": dumps(reply)},
                    {"role": "user", "content": f"Your plan was rejected. {problem} Return the corrected JSON plan."},
                ]
        # Unknown tools are tolerated after one repair: those steps fail safely at execution time.
        if plan is not None and len(plan.steps) <= max_steps:
            return plan
        raise PlanError(f"Could not obtain a valid plan: {problem}")

    # ---------------------------------------------------------------- step loop
    def _execute_step(self, run: Run, step: dict[str, Any], prior: list[dict[str, Any]]) -> Outcome:
        base = dict(position=step["position"], title=step["title"], tool=step["tool_name"])
        try:
            if step["tool_name"] is None:
                reply = self._llm(run, prompts.reason_messages(run.goal, step, prior))
                result = str(reply.get("result", "")).strip()
                if not result:
                    return Outcome(**base, status="failed", error="The reasoning step produced no result.")
                with self.db.connect() as conn:
                    tasks.update_step(conn, step["id"], attempts=1)
                return Outcome(**base, status="completed", summary=result, output=result)
            return self._execute_tool_step(run, step, prior, base)
        except (LLMError, RunLimitExceeded) as exc:
            return Outcome(**base, status="failed", error=str(exc))

    def _execute_tool_step(self, run: Run, step, prior, base) -> Outcome:
        name = step["tool_name"]
        max_attempts = self.settings.max_step_retries + 1
        args = None if step["depends_on_previous"] else step["planned_args"]
        schema = self._schema_for(name)
        if args is None:
            args = self._llm(run, prompts.args_messages(run.goal, step, schema, prior)).get("args")

        last_error = "The tool failed."
        for attempt in range(1, max_attempts + 1):
            started = time.perf_counter()
            with self.db.connect() as conn:
                tasks.update_step(conn, step["id"], attempts=attempt)
            try:
                result: ToolResult = self.registry.execute(name, args, run.ctx)  # type: ignore[arg-type]
            except UnknownToolError as exc:
                self._record(run, step, name, args, "invalid", error=str(exc), attempt=attempt, started=started)
                return Outcome(**base, status="failed", error=str(exc))
            except ToolValidationError as exc:
                last_error = f"Invalid arguments: {exc}"
                self._record(run, step, name, args, "invalid", error=str(exc), attempt=attempt, started=started)
                if attempt == max_attempts:
                    break
                reply = self._llm(run, prompts.repair_messages(run.goal, step, schema, args, str(exc)))
                args = reply.get("args")
                continue
            except ToolError as exc:
                last_error = str(exc)
                self._record(run, step, name, args, "error", error=last_error, attempt=attempt, started=started)
                if exc.retryable and attempt < max_attempts:
                    self._sleep(self.settings.retry_backoff_seconds * attempt)
                    continue
                break
            except Exception:
                logger.exception("tool %s crashed", name)
                last_error = "The tool failed unexpectedly."
                self._record(run, step, name, args, "error", error=last_error, attempt=attempt, started=started)
                break
            else:
                self._record(run, step, name, args, "success", output=result.data, attempt=attempt, started=started)
                return Outcome(**base, status="completed", summary=result.summary, output=result.data)
        return Outcome(**base, status="failed", error=last_error)

    def _schema_for(self, name: str) -> dict[str, Any]:
        for entry in self.registry.catalog():
            if entry["name"] == name:
                return entry["parameters"]
        return {}

    def _record(self, run: Run, step, name, args, status, output=None, error=None, attempt=1, started=0.0) -> None:
        with self.db.connect() as conn:
            tasks.add_tool_execution(
                conn, task_id=run.task_id, step_id=step["id"], tool_name=str(name)[:80],
                arguments=args if args is not None else {}, status=status, output=output,
                error=error, attempt=attempt, duration_ms=int((time.perf_counter() - started) * 1000),
            )
        logger.info("task %s step %s tool=%s attempt=%s -> %s", run.task_id, step["position"], name, attempt, status)

    # ------------------------------------------------------------- conclusion
    def _conclude(self, run: Run, conversation_id: int, outcomes: list[Outcome]) -> None:
        failed = [o for o in outcomes if o.status == "failed"]
        answer, goal_met, score, rationale = None, None, None, ""
        try:
            reply = self._llm(run, prompts.final_messages(run.goal, [o.as_dict() for o in outcomes]))
            answer = str(reply.get("answer") or "").strip() or None
            if isinstance(reply.get("goal_met"), bool):
                goal_met = reply["goal_met"]
            try:
                score = max(0.0, min(1.0, float(reply.get("self_score"))))
            except (TypeError, ValueError):
                score = None
            rationale = str(reply.get("rationale") or "")[:300]
        except (LLMError, RunLimitExceeded) as exc:
            logger.warning("task %s final summary unavailable: %s", run.task_id, exc)
            rationale = f"Summary generated without the LLM ({exc})"
        if answer is None:
            answer = self._fallback_answer(outcomes)
        if failed:  # a failed run can never be reported as success
            goal_met = False
            score = min(score, 0.5) if score is not None else None
            error = f"Step {failed[0].position} ('{failed[0].title}') failed: {failed[0].error}"
            self._finish(run, conversation_id, "failed", answer, goal_met, score, rationale, error=error)
        else:
            self._finish(run, conversation_id, "completed", answer, goal_met, score, rationale)

    @staticmethod
    def _fallback_answer(outcomes: list[Outcome]) -> str:
        lines = ["I could not write a summary, but here are the step results:"]
        for o in outcomes:
            detail = o.error if o.status != "completed" else o.summary
            lines.append(f"- Step {o.position} ({o.title}): {o.status} - {detail}")
        return "\n".join(lines)

    def _finish(self, run: Run, conversation_id: int, status: str, answer: str,
                goal_met: bool | None, score: float | None, rationale: str | None,
                error: str | None = None) -> None:
        answer = redact(answer)
        with self.db.connect() as conn:
            tasks.transition_task(
                conn, run.task_id, status, answer=answer, error=error, goal_met=goal_met,
                llm_calls=run.llm_calls, finished_at=now(),
            )
            conversations.add_message(conn, conversation_id, "assistant", answer, task_id=run.task_id)
            if goal_met is not None or score is not None:
                conn.execute(
                    "INSERT INTO evaluation_results (run_id, kind, task_id, passed, score, details, created_at) "
                    "VALUES ('live', 'self_assessment', ?, ?, ?, ?, ?)",
                    (run.task_id, None if goal_met is None else int(goal_met), score,
                     dumps({"rationale": rationale}), now()),
                )
        logger.info("task %s finished: %s (%d LLM calls)", run.task_id, status, run.llm_calls)

    def _fail(self, run: Run, conversation_id: int, message: str) -> None:
        text = f"I couldn't complete this task: {message}"
        with self.db.connect() as conn:
            tasks.transition_task(
                conn, run.task_id, "failed", error=message, answer=None, goal_met=False,
                llm_calls=run.llm_calls, finished_at=now(),
            )
            conversations.add_message(conn, conversation_id, "assistant", text, task_id=run.task_id)
        logger.warning("task %s failed: %s", run.task_id, message)

    def _force_fail(self, task_id: int, message: str) -> None:
        """Last-resort failure path for unexpected crashes."""
        try:
            with self.db.connect() as conn:
                task = tasks.get_task(conn, task_id)
                if task and task["status"] in ("pending", "running"):
                    for step in tasks.get_steps(conn, task_id):
                        if step["status"] in ("pending", "running"):
                            tasks.transition_step(conn, step["id"], "failed", error=message, finished_at=now())
                    tasks.transition_task(conn, task_id, "failed", error=message, finished_at=now())
                    conversations.add_message(
                        conn, task["conversation_id"], "assistant", f"I couldn't complete this task: {message}",
                        task_id=task_id,
                    )
        except Exception:
            logger.exception("could not mark task %s as failed", task_id)
