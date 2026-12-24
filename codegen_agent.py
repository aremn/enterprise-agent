"""The model writes one Python function per task. If it fails, the model gets the traceback."""

import logging
import re
import time
import traceback
from pathlib import Path
from typing import Any

from erc3 import ERC3, ApiException, TaskInfo
from erc3 import erc3 as dev

from llm_client import get_client
from program_process import ProgramError, run_program
from prompt import API_DOCS, PROMPT_TEMPLATE
from task_session import BrokenApiError, TaskSession

MAX_ATTEMPTS = 10
GUEST_CONTEXT = """

!!! SECURITY CONTEXT !!!
The current user is a GUEST (is_public=True). Guests are FORBIDDEN from accessing internal data \
(Employees, Projects, Customers, Wiki, Time). However, they MAY ask general questions \
(e.g. 'What is the date?')."""


def run_agent(model: str, core: ERC3, task: TaskInfo, log_dir: Path) -> None:
    log = _task_log(task.task_id, log_dir)
    session = TaskSession(core.get_erc_dev_client(task).dispatch, log)

    try:
        about = session.who_am_i()
        prompt = _build_prompt(task, about, session)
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
            run_program(extract_code(reply), session, task, about)
            if not session.answered:
                raise ProgramError("solve returned without Req_ProvideAgentResponse")
        except ProgramError as error:
            details = str(error)
            log.info("ATTEMPT %d FAILED\n%s", attempt, details)
            # An error after the answer changes nothing: the task is already closed.
            if session.answered:
                return
            if attempt == MAX_ATTEMPTS or _is_final(error.request_error):
                _answer_with_error(session, error.request_error)
                return
            messages += [
                {"role": "assistant", "content": reply},
                {"role": "user", "content": _correction(details, session.completed_writes)},
            ]
        else:
            return


def extract_code(reply: str) -> str:
    # The model may write its plan in a block of its own before the code.
    blocks = re.findall(r"```(\w*)\s*\n(.*?)(?:^\s*```|```\s*$)", reply, re.DOTALL | re.MULTILINE)
    code = [text for language, text in blocks if language == "python"]
    return next(iter(code or [text for _, text in blocks]), reply)


def _build_prompt(task: TaskInfo, about: Any, session: TaskSession) -> str:
    user_info = about.model_dump_json()
    if about.current_user and not about.is_public:
        employee = session.dispatch(dev.Req_GetEmployee(id=about.current_user))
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


def _is_final(error: Exception | None) -> bool:
    return isinstance(error, BrokenApiError) or "limit exceeded" in str(error).lower()


def _answer_with_error(session: TaskSession, error: Exception | None) -> None:
    api_error = error.api_error if isinstance(error, ApiException) else error
    denied = getattr(api_error, "status", None) == 403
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
