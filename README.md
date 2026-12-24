# Enterprise agent

Agent with role-based access controls for [Enterprise RAG Challenge 3](https://erc.timetoact-group.at/assets/erc3.html), a benchmark where an agent acts for an employee through a simulated company's APIs: staff, projects, customers, wiki and time tracking. Some tasks must be refused, and some API calls fail on purpose.

Prize-round finalist. Developed over 75 automated evaluations across 23 business tasks.

## How it works

```mermaid
flowchart LR
    T[Task and user role] --> L[Model writes solve]
    L --> X[Run generated code]
    X --> G{Request guards}
    G -->|allowed| A[Company API]
    G -->|denied| X
    A --> X
    X -->|exception and traceback| L
    X --> R[Typed outcome and links]
```

The model writes one Python function per task instead of making a tool call per step. Loops, filters and joins across API pages then run as code.

Rules that must always hold are deterministic checks in [`request_guards.py`](request_guards.py), not only in the prompt:

- **Guests** can identify themselves and respond. Any other request is denied before it reaches the API.
- **Partial updates** are completed from the current record. The API replaces whole records and the SDK turns an omitted list into `[]`, so changing a salary would otherwise erase the employee's skills.
- **Failed reads block writes.** If the current record cannot be loaded, nothing is updated.

A project lookup in [`smart_helpers.py`](smart_helpers.py) can require membership. If the user is on none of the matching projects, the result is empty, not the closest name.

A failed program is corrected by the model and run again, up to 10 times. [`task_session.py`](task_session.py) keeps that safe:

- **A repeated write is not sent twice.** A change saved by an earlier attempt returns its saved response, unless a later change replaced it.
- **A task is answered once.** An error after the answer does not start another attempt.
- **A broken API ends the task.** Search helpers do not report a failed request as "not found".

## Run

Requires Python 3.11+, [uv](https://docs.astral.sh/uv/), an OpenAI key and an ERC3 account.

```sh
uv sync
uv run python main.py --benchmark erc3-prod --workspace my --model gpt-5.1
```

Set `OPENAI_API_KEY` and `ERC3_API_KEY` in the environment. `--specs id1,id2` runs selected tasks. Scores, durations and evaluation details are written to `logs/runs/`.

```sh
uv run pytest
```

Tests run offline.

## Limits

- Generated code runs in the agent's process. The import allowlist prevents mistakes, not attacks. Use trusted tasks only.
- The API is still responsible for authorization. The guards cover guests and updates, not every business rule. Membership in a project lookup is checked only when the program asks for it.
- A corrected program can phrase an earlier write differently. The model is told what was already saved, but only identical requests are blocked.
- The code was restructured after the last scored run, so the benchmark results belong to the earlier version.
