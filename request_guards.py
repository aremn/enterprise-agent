"""Deterministic checks applied to every API request made by generated code.

The prompt also states these rules, but a prompt is not an access control: these checks run in
the dispatch wrapper, so a rule the model forgets still applies. This is not a sandbox.
"""

from collections.abc import Callable
from typing import Any

from erc3 import erc3 as dev

GUEST_REQUESTS = (dev.Req_WhoAmI, dev.Req_ProvideAgentResponse)

EMPLOYEE_FIELDS = ("notes", "salary", "skills", "wills", "location", "department")


class GuestAccessError(PermissionError):
    status = 403

    def __init__(self, request: Any):
        super().__init__(f"403 forbidden: guests cannot call {type(request).__name__}")


def check_guest_access(request: Any, *, is_public: bool) -> None:
    if is_public and not isinstance(request, GUEST_REQUESTS):
        raise GuestAccessError(request)


def complete_partial_update(dispatch: Callable[[Any], Any], request: Any) -> None:
    """Fill the fields an update left out with their current values.

    The API replaces the whole record. The SDK defaults omitted lists to [], so a salary update
    would erase skills. `model_fields_set` separates "not provided" from "set to empty".
    If the current record cannot be read, the error propagates and nothing is written.
    """
    if isinstance(request, dev.Req_UpdateEmployeeInfo):
        fields = EMPLOYEE_FIELDS
    elif isinstance(request, dev.Req_UpdateProjectTeam):
        fields = ("team",)
    else:
        return

    missing = [
        name
        for name in fields
        if name not in request.model_fields_set or getattr(request, name) is None
    ]
    if not missing:
        return

    if isinstance(request, dev.Req_UpdateEmployeeInfo):
        current = dispatch(dev.Req_GetEmployee(id=request.employee)).employee
    else:
        current = dispatch(dev.Req_GetProject(id=request.id)).project
    if current is None:
        raise LookupError(f"Record not found, update blocked: {type(request).__name__}")
    for name in missing:
        setattr(request, name, getattr(current, name))
