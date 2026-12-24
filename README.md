# Enterprise agent

Agent for [Enterprise RAG Challenge 3](https://erc.timetoact-group.at/assets/erc3.html), a benchmark where an agent acts for an employee through a simulated company's APIs: staff, projects, customers, wiki and time tracking. Some tasks must be refused, and some API calls fail on purpose.

Developed over 75 evaluation runs on 23 tasks.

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

Rules that must always hold are in [`request_guards.py`](request_guards.py), not only in the prompt:

- **Guests** can identify themselves and respond. Any other request is denied before it reaches the API.
- **Partial updates** are completed from the current record. The API replaces whole records and the SDK turns an omitted list into `[]`, so changing a salary would otherwise erase the employee's skills.
- **Failed reads block writes.** If the current record cannot be loaded, nothing is updated.
- **Project lookups fail closed.** If the user is on none of the matching projects, the result is empty.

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
- The API is still responsible for authorization. The guards cover guests, updates and project lookup, not every business rule.
- `store_agent.py` is a structured-output variant and does not use the guards.
