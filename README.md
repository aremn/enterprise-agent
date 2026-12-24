# Enterprise agent

Agent with role-based access controls for [Enterprise RAG Challenge 3](https://erc.timetoact-group.at/assets/erc3.html), a benchmark where an agent acts for an employee through a simulated company's APIs: staff, projects, customers, wiki and time tracking. Some tasks must be refused, and some API calls fail on purpose.

Prize-round finalist. Developed over 75 automated evaluations across 23 business tasks.

## How it works

```mermaid
flowchart LR
    T[Task and user role] --> L[Model writes solve]
    L --> X[Run generated code<br/>in its own process]
    X --> G{Request guards}
    G -->|allowed| A[Company API]
    G -->|denied| X
    A --> X
    X -->|exception and traceback| L
    X --> R[Typed outcome and links]
```

The model writes one Python function per task instead of making a tool call per step. Loops, filters and joins across API pages then run as code.

That code runs in [a separate process](program_process.py) without keys and without a connection to the API. It sends requests as JSON lines, and the agent's process checks and forwards them. Before this change one line of generated code, `api.dispatch.__self__._dispatch(...)`, could skip every check below. A program that runs longer than five minutes is stopped, but a request that was already sent is not cut off.

Rules that must always hold are deterministic checks in [`request_guards.py`](request_guards.py), not only in the prompt:

- **Guests** can identify themselves and respond. Any other request is denied before it reaches the API.
- **Partial updates** are completed from the current record. The API replaces whole records and the SDK turns an omitted list into `[]`, so changing a salary would otherwise erase the employee's skills.
- **Failed reads block writes.** If the current record cannot be loaded, nothing is updated.

A project lookup in [`smart_helpers.py`](smart_helpers.py) can require membership. If the user is on none of the matching projects, the result is empty, not the closest name.

A failed program is corrected by the model and run again, up to 10 times. [`task_session.py`](task_session.py) keeps that safe:

- **A repeated write is not sent twice.** A change saved by an earlier attempt returns its saved response, unless a later change replaced it.
- **A task is answered once.** An error after the answer does not start another attempt.
- **A lost response to a write ends the task.** The change may have been saved, and sending it again could log the same hours twice.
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

- The process has the same user rights as the agent, so it could still read files or open a network connection. The import allowlist prevents mistakes, not attacks. For untrusted tasks, run it in a container without network.
- The API is still responsible for authorization. The guards cover guests and updates, not every business rule. Membership in a project lookup is checked only when the program asks for it.
- A corrected program can phrase an earlier write differently. The model is told what was already saved, but only identical requests are blocked.
- The code was restructured after the last scored run, so the benchmark results belong to the earlier version.
