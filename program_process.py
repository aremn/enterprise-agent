"""Runs generated code in its own process.

The process has no API connection and no keys. It sends requests as JSON lines, and this side
checks them, so nothing the program does to its own objects can skip a check.
"""

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from queue import Empty, Queue
from threading import Thread
from typing import IO, Any

from erc3 import ApiException, TaskInfo
from erc3 import erc3 as dev
from pydantic import BaseModel

from task_session import BrokenApiError, TaskSession

CHILD = Path(__file__).with_name("program_child.py")
TIMEOUT_SECONDS = 300


class ProgramError(Exception):
    """The program failed. The message goes back to the model."""

    def __init__(self, message: str, request_error: Exception | None = None):
        super().__init__(message)
        self.request_error = request_error
        """The API error that ended the program, if it was one."""


def run_program(
    code: str,
    session: TaskSession,
    task: TaskInfo,
    about: Any,
    *,
    timeout_seconds: float = TIMEOUT_SECONDS,
) -> None:
    start = {"code": code, "about": about.model_dump(mode="json"), "task_text": task.task_text}
    start["task_id"] = task.task_id
    deadline = time.monotonic() + timeout_seconds
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory:
        process = subprocess.Popen(
            [sys.executable, CHILD],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            cwd=directory,
            env=_environment(),
            encoding="utf-8",
        )
        try:
            lines: Queue[str] = Queue()
            Thread(target=_read, args=(process.stdout, lines), daemon=True).start()
            _send(process.stdin, start)
            _serve(process.stdin, lines, session, deadline)
        finally:
            process.kill()
            process.wait()


def _serve(stdin: IO[str], lines: Queue[str], session: TaskSession, deadline: float) -> None:
    errors: list[Exception] = []
    while True:
        try:
            line = lines.get(timeout=max(0, deadline - time.monotonic()))
        except Empty:
            raise ProgramError("The program took too long and was stopped") from None
        if not line:
            raise ProgramError("The program ended without a result")
        message = json.loads(line)
        if message["kind"] == "done":
            return
        if message["kind"] == "failed":
            index = message["request_error"]
            raise ProgramError(message["traceback"], None if index is None else errors[index])
        try:
            response = session.dispatch(_request(message))
        except BrokenApiError as error:  # the program must not catch it and go on
            raise ProgramError(str(error), error) from None
        except Exception as error:
            errors.append(error)
            _send(stdin, {"error": _describe(error), "index": len(errors) - 1})
        else:
            _send(stdin, {"type": type(response).__name__, "body": _dump(response)})


def _request(message: dict[str, Any]) -> BaseModel:
    name = message["type"]
    if not name.startswith("Req_") or not hasattr(dev, name):
        raise ValueError(f"Unknown request: {name}")
    return getattr(dev, name).model_validate(message["body"])


def _dump(response: BaseModel | None) -> Any:
    return None if response is None else response.model_dump(mode="json")


def _describe(error: Exception) -> dict[str, Any]:
    api_error = error.api_error.model_dump(mode="json") if isinstance(error, ApiException) else None
    return {"message": f"{type(error).__name__}: {error}", "api_error": api_error}


def _environment() -> dict[str, str]:
    """No keys. Windows cannot start Python without SYSTEMROOT."""
    system = {name: os.environ[name] for name in ("SYSTEMROOT",) if name in os.environ}
    return {**system, "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"}


def _read(stdout: IO[str], lines: Queue[str]) -> None:
    for line in stdout:
        lines.put(line)
    lines.put("")


def _send(stdin: IO[str], message: dict[str, Any]) -> None:
    try:
        stdin.write(json.dumps(message) + "\n")
        stdin.flush()
    except OSError:
        raise ProgramError("The program ended without a result") from None
