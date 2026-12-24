"""The model writes one Python function per task. If it fails, the model gets the traceback."""

import builtins
import logging
import re
import time
import traceback
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from erc3 import ERC3, ApiException, TaskInfo
from erc3 import erc3 as dev

from llm_client import get_client
from prompt import API_DOCS, PROMPT_TEMPLATE
from smart_helpers import SmartHelpers
from task_session import BrokenApiError, TaskSession

MAX_ATTEMPTS = 10
ALLOWED_IMPORTS = {
    "collections",
    "datetime",
    "itertools",
    "math",
    "random",
    "re",
    "statistics",
    "traceback",
}
GUEST_CONTEXT = """

!!! SECURITY CONTEXT !!!
The current user is a GUEST (is_public=True). Guests are FORBIDDEN from accessing internal data \
(Employees, Projects, Customers, Wiki, Time). However, they MAY ask general questions \
(e.g. 'What is the date?')."""


class InvalidProgram(Exception):
    """The generated code cannot be used. The message goes back to the model."""


def run_agent(model: str, core: ERC3, task: TaskInfo, log_dir: Path) -> None:
    log = _task_log(task.task_id, log_dir)
    client = core.get_erc_dev_client(task)
    about = client.who_am_i()
    session = TaskSession(client.dispatch, log, is_public=about.is_public)
    # Generated code gets only `dispatch`. The client's own methods bypass the checks.
    api = SimpleNamespace(dispatch=session.dispatch)
    helpers = SmartHelpers(api, dev)
    helpers.set_context(about)

    try:
        prompt = _build_prompt(task, about, api)
    except Exception as error:
        log.info("PROMPT FAILED\n%s", traceback.format_exc())
        _answer_with_error(session, error)
        return
    log.info("PROMPT\n%s", prompt)
    messages = [{"role": "user", "content": prompt}]

    for attempt in range(1, MAX_ATTEMPTS + 1):
        reply = _ask_model(model, messages, core, task)
        log.info("ATTEMPT %d\n%s", attempt, reply)
        session.begin_attempt()
        try:
            run_program(extract_code(reply), api, task, about, helpers)
            if not session.answered:
                raise InvalidProgram("solve returned without Req_ProvideAgentResponse")
        except Exception as error:
            details = traceback.format_exc()
            log.info("ATTEMPT %d FAILED\n%s", attempt, details)
            # An error after the answer changes nothing: the task is already closed.
            if session.answered:
                return
            if attempt == MAX_ATTEMPTS or _is_final(error):
                _answer_with_error(session, error)
                return
            messages += [
                {"role": "assistant", "content": reply},
                {"role": "user", "content": _correction(details, session.completed_writes)},
            ]
        else:
            return


def extract_code(reply: str) -> str:
    match = re.search(r"```(?:python)?\s*\n(.*?)```", reply, re.DOTALL)
    return match[1] if match else reply


def run_program(code: str, api: Any, task: TaskInfo, about: Any, helpers: SmartHelpers) -> None:
    """Run generated code in this process. The import list prevents mistakes, not attacks."""
    env = {
        "__builtins__": {**vars(builtins), "__import__": _guarded_import},
        "dev": dev,
        "ApiException": ApiException,
        "List": list,
        "Dict": dict,
        "Any": Any,
    }
    exec(code, env)
    if "solve" not in env:
        raise InvalidProgram("The code does not define solve")
    env["solve"](api, dev, task, about, helpers)


def _guarded_import(name: str, *args: Any, **kwargs: Any) -> Any:
    if name.split(".")[0] not in ALLOWED_IMPORTS:
        raise ImportError(f"Import '{name}' is not allowed in this environment.")
    return __import__(name, *args, **kwargs)


def _build_prompt(task: TaskInfo, about: Any, api: Any) -> str:
    user_info = about.model_dump_json()
    if about.current_user and not about.is_public:
        employee = api.dispatch(dev.Req_GetEmployee(id=about.current_user))
        user_info += "\n" + employee.model_dump_json()
    return PROMPT_TEMPLATE.format(
        task_text=task.task_text,
        api_docs=API_DOCS + (GUEST_CONTEXT if about.is_public else ""),
        user_info=user_info,
    )


def _ask_model(model: str, messages: list[dict[str, str]], core: ERC3, task: TaskInfo) -> str:
    started = time.monotonic()
    completion = get_client().chat.completions.create(
        model=model, messages=messages, temperature=0.3
    )
    reply = completion.choices[0].message.content or ""
    usage = completion.usage
    cached = usage.prompt_tokens_details
    core.log_llm(
        task_id=task.task_id,
        completion=reply,
        model=model,
        duration_sec=time.monotonic() - started,
        prompt_tokens=usage.prompt_tokens,
        cached_prompt_tokens=cached.cached_tokens if cached else None,
        completion_tokens=usage.completion_tokens,
    )
    return reply


def _correction(details: str, writes: list[str]) -> str:
    text = f"The code failed with the following exception details:\n{details}\n\n"
    if writes:
        text += (
            "These changes were already saved. Do not make them again in another form:\n"
            + "\n".join(writes)
            + "\n\n"
        )
    return text + (
        "Please fix the code, add defensive checks for missing/null fields, "
        "and output the corrected `solve` implementation."
    )


def _is_final(error: Exception) -> bool:
    return isinstance(error, BrokenApiError) or "limit exceeded" in str(error).lower()


def _answer_with_error(session: TaskSession, error: Exception) -> None:
    denied = getattr(error, "status", None) == 403
    session.dispatch(
        dev.Req_ProvideAgentResponse(
            message="Access denied" if denied else "The task could not be completed",
            outcome="denied_security" if denied else "error_internal",
            links=[],
        )
    )


def _task_log(task_id: str, log_dir: Path) -> logging.Logger:
    log = logging.getLogger(f"task.{task_id}")
    log.setLevel(logging.INFO)
    log.propagate = False
    log.handlers = [logging.FileHandler(log_dir / f"{task_id}.log", encoding="utf-8", delay=True)]
    log.handlers[0].setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    return log
