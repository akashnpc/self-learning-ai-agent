# Self-Learning Agent FAQ

## What can the agent do?
It breaks a goal into steps and uses tools: a calculator, date and time utilities, search over uploaded documents, this knowledge base, and a notes and to-do manager.

## How does memory work?
Long-term memories are facts and preferences the user saves explicitly. They are stored in SQLite, retrieved by relevance for later tasks, and can be viewed, edited and deleted on the Memory page. Conversation history is stored separately.

## How does it learn from feedback?
Ratings and comments change application-level signals: the ranking of memories, guidance notes included in future plans, and tool statistics shown to the planner. The language model's weights are never changed.

## Can it run shell commands?
No. The agent can only call the fixed set of validated tools. Arbitrary code or shell execution is not possible.
