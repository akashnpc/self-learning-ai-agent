"""Feedback recording and the application-level effects it has."""

import pytest

from app.repos import feedback, memories, stats, tasks
from tests.fakes import final, plan, step


def finish_task(db, make_runner, submit, goal="What is my dog's name?", tool=False):
    task_id = submit(goal)
    if tool:
        replies = [plan(step("Add", "calculator", {"expression": "1+1"})), final("2")]
    else:
        replies = [plan(direct_answer="Biscuit")]
    runner, _ = make_runner(replies)
    runner.run_task(task_id)
    return task_id


def test_feedback_is_recorded_and_can_be_updated(db, make_runner, submit):
    task_id = finish_task(db, make_runner, submit)
    with db.connect() as conn:
        fb = feedback.record_feedback(conn, task_id, 4, "Nice and short")
        assert fb["rating"] == 4 and fb["comment"] == "Nice and short"
        feedback.record_feedback(conn, task_id, 2, "Actually wrong")
        assert conn.execute("SELECT COUNT(*) AS n FROM feedback").fetchone()["n"] == 1
        assert tasks.get_feedback(conn, task_id)["rating"] == 2
        row = conn.execute("SELECT * FROM evaluation_results WHERE kind='user_feedback'").fetchall()
    assert len(row) == 1 and row[0]["score"] == 0.25 and not row[0]["passed"]


def test_feedback_validation(db, make_runner, submit):
    task_id = finish_task(db, make_runner, submit)
    with db.connect() as conn:
        with pytest.raises(ValueError):
            feedback.record_feedback(conn, task_id, 0)
        with pytest.raises(ValueError):
            feedback.record_feedback(conn, task_id, 6)
        with pytest.raises(feedback.TaskNotFound):
            feedback.record_feedback(conn, 12345, 5)


def test_feedback_requires_a_finished_task(db, submit):
    task_id = submit("still pending")
    with db.connect() as conn:
        with pytest.raises(feedback.TaskNotFinished):
            feedback.record_feedback(conn, task_id, 5)


def test_sensitive_data_in_comments_is_redacted(db, make_runner, submit):
    task_id = finish_task(db, make_runner, submit)
    with db.connect() as conn:
        fb = feedback.record_feedback(conn, task_id, 1, "wrong, my password is hunter2")
        stored = [m["content"] for m in memories.list_memories(conn)]
    assert "hunter2" not in fb["comment"] and all("hunter2" not in s for s in stored)


def test_ratings_change_memory_ranking(db, make_runner, submit):
    with db.connect() as conn:
        good = memories.create_memory(conn, "My dog is called Biscuit", "fact")
        bad = memories.create_memory(conn, "My dog is called Rex", "fact")
    # Both memories were retrieved for tasks; one task got 5 stars, the other 1 star.
    t_good, t_bad = submit("What is my dog called?"), submit("What is my dog called today?")
    with db.connect() as conn:
        tasks.transition_task(conn, t_good, "running"); tasks.transition_task(conn, t_good, "completed", retrieved_memory_ids=[good["id"]])
        tasks.transition_task(conn, t_bad, "running"); tasks.transition_task(conn, t_bad, "completed", retrieved_memory_ids=[bad["id"]])
        before = {m["id"]: m["score"] for m in memories.retrieve(conn, "my dog called")}
        assert before[good["id"]] == before[bad["id"]]
        feedback.record_feedback(conn, t_good, 5)
        feedback.record_feedback(conn, t_bad, 1)
        after = memories.retrieve(conn, "my dog called")
    assert after[0]["id"] == good["id"] and after[0]["score"] > after[1]["score"]
    assert {m["id"]: m["usefulness"] for m in after} == {good["id"]: 1, bad["id"]: -1}


def test_re_rating_applies_only_the_difference(db, submit):
    with db.connect() as conn:
        mem = memories.create_memory(conn, "I like tea", "fact")
    task_id = submit("tea please")
    with db.connect() as conn:
        tasks.transition_task(conn, task_id, "running")
        tasks.transition_task(conn, task_id, "completed", retrieved_memory_ids=[mem["id"]])
        for rating, expected in [(5, 1), (5, 1), (3, 0), (1, -1), (5, 1)]:
            feedback.record_feedback(conn, task_id, rating)
            assert memories.get_memory(conn, mem["id"])["usefulness"] == expected


def test_usefulness_is_clamped_and_never_hides_a_memory(db, submit):
    with db.connect() as conn:
        mem = memories.create_memory(conn, "I like tea", "fact")
        for _ in range(20):
            memories.adjust_usefulness(conn, [mem["id"]], -1)
        assert memories.get_memory(conn, mem["id"])["usefulness"] == -memories.USEFULNESS_LIMIT
        assert [m["id"] for m in memories.retrieve(conn, "tea")] == [mem["id"]]  # demoted, still available


def test_comment_becomes_visible_guidance_for_similar_future_tasks(db, make_runner, submit):
    task_id = finish_task(db, make_runner, submit, goal="Convert 5 miles to kilometres")
    with db.connect() as conn:
        feedback.record_feedback(conn, task_id, 2, "Always show the unit conversion formula")
        guidance = [m for m in memories.list_memories(conn) if m["category"] == "guidance"]
        assert len(guidance) == 1 and guidance[0]["source"] == "feedback"
        assert "conversion formula" in guidance[0]["content"]
        # retrieved for a similar task, but not for an unrelated one
        assert memories.retrieve(conn, "Convert 10 miles to kilometres")[0]["id"] == guidance[0]["id"]
        assert memories.retrieve(conn, "Book a flight to Rome") == []

    # ...and it reaches the planner prompt of the next similar task
    next_id = submit("Convert 12 miles to kilometres")
    runner, llm = make_runner([plan(direct_answer="ok")])
    runner.run_task(next_id)
    assert "Always show the unit conversion formula" in llm.calls[0][1]["content"]
    assert "earlier feedback" in llm.calls[0][1]["content"]


def test_learning_from_comment_is_optional_and_replaced_on_update(db, make_runner, submit):
    task_id = finish_task(db, make_runner, submit)
    with db.connect() as conn:
        feedback.record_feedback(conn, task_id, 2, "Too long", learn_from_comment=False)
        assert memories.list_memories(conn) == []
        feedback.record_feedback(conn, task_id, 2, "Too long")
        feedback.record_feedback(conn, task_id, 4, "Better now")
        contents = [m["content"] for m in memories.list_memories(conn)]
    assert len(contents) == 1 and "Better now" in contents[0]  # the old guidance was replaced, not duplicated


def test_tool_stats_and_hints_reflect_results_and_ratings(db, make_runner, submit):
    ids = [finish_task(db, make_runner, submit, goal=f"Compute {i} plus one", tool=True) for i in range(3)]
    with db.connect() as conn:
        [before] = stats.tool_hints(conn)
        assert "averaged" not in before  # reliability only: no user ratings recorded yet
        for task_id in ids:
            feedback.record_feedback(conn, task_id, 1)
        [calc] = stats.tool_stats(conn)
        hints = stats.tool_hints(conn)
    assert calc["tool_name"] == "calculator" and calc["runs"] == 3 and calc["successes"] == 3
    assert calc["avg_rating"] == 1.0
    assert len(hints) == 1 and "100% succeeded" in hints[0] and "averaged 1.0/5" in hints[0] and "unhappy" in hints[0]

    # the hint is delivered to the planner
    runner, llm = make_runner([plan(direct_answer="ok")])
    runner.run_task(submit("Compute 9 plus one"))
    assert "Tool performance hints" in llm.calls[0][1]["content"] and "calculator" in llm.calls[0][1]["content"]
