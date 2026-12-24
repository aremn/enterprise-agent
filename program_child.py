"""The process that generated code runs in. See program_process.py."""

import builtins
import json
import sys
import traceback
from types import SimpleNamespace
from typing import IO, Any

from erc3 import ApiError, ApiException
from erc3 import erc3 as dev

from smart_helpers import SmartHelpers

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


class RequestError(RuntimeError):
    """The request was refused, or the API is broken."""


class Api:
    def __init__(self, requests: IO[str], responses: IO[str]):
        self._requests = requests
        self._responses = responses

    def dispatch(self, request: Any) -> Any:
        # Only the fields that were set: a missing field must stay different from an empty one.
        # `request.skills.append(...)` sets a field too, but Pydantic does not notice it.
        for name, field in type(request).model_fields.items():
            if getattr(request, name) != field.get_default(call_default_factory=True):
                request.model_fields_set.add(name)
        body = request.model_dump(mode="json", exclude_unset=True)
        send(self._requests, {"kind": "request", "type": type(request).__name__, "body": body})
        reply = json.loads(self._responses.readline())
        if "error" not in reply:
            if reply["body"] is None:
                return None
            return getattr(dev, reply["type"]).model_validate(reply["body"])
        details = reply["error"]["api_error"]
        if details is None:
            error = RequestError(reply["error"]["message"])
        else:
            error = ApiException(ApiError.model_validate(details))
        error.request_index = reply["index"]
        raise error


def main() -> None:
    output, sys.stdout = sys.stdout, sys.stderr  # what the program prints is not a request
    start = json.loads(sys.stdin.readline())
    api = Api(output, sys.stdin)
    about = dev.Resp_WhoAmI.model_validate(start["about"])
    task = SimpleNamespace(task_id=start["task_id"], task_text=start["task_text"])
    helpers = SmartHelpers(api, dev)
    helpers.set_context(about)
    try:
        run(start["code"], api, task, about, helpers)
    except Exception as error:
        index = getattr(error, "request_index", None)
        details = traceback.format_exc()
        send(output, {"kind": "failed", "traceback": details, "request_error": index})
    else:
        send(output, {"kind": "done"})


def run(code: str, api: Api, task: Any, about: Any, helpers: SmartHelpers) -> None:
    env = {
        "__builtins__": {**vars(builtins), "__import__": guarded_import},
        "dev": dev,
        "ApiException": ApiException,
        "List": list,
        "Dict": dict,
        "Any": Any,
    }
    exec(code, env)
    if "solve" not in env:
        raise RuntimeError("The code does not define solve")
    env["solve"](api, dev, task, about, helpers)


def guarded_import(name: str, *args: Any, **kwargs: Any) -> Any:
    if name.split(".")[0] not in ALLOWED_IMPORTS:
        raise ImportError(f"Import '{name}' is not allowed in this environment.")
    return __import__(name, *args, **kwargs)


def send(output: IO[str], message: dict[str, Any]) -> None:
    output.write(json.dumps(message) + "\n")
    output.flush()


if __name__ == "__main__":
    main()
