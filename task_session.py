"""One task's connection to the company API. Generated code can only reach it through dispatch."""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from erc3 import ApiException
from erc3 import erc3 as dev

from request_guards import check_guest_access, complete_partial_update

MAX_PAGE_SIZE = 5
PAGED_REQUESTS = (
    dev.Req_ListEmployees,
    dev.Req_ListProjects,
    dev.Req_ListCustomers,
    dev.Req_SearchEmployees,
    dev.Req_SearchProjects,
    dev.Req_SearchCustomers,
    dev.Req_SearchTimeEntries,
)
WRITE_REQUESTS = (
    dev.Req_LogTimeEntry,
    dev.Req_UpdateEmployeeInfo,
    dev.Req_UpdateProjectStatus,
    dev.Req_UpdateProjectTeam,
    dev.Req_UpdateTimeEntry,
    dev.Req_UpdateWiki,
)


class BrokenApiError(RuntimeError):
    """The API returned nothing, or a write may have been saved. Another attempt cannot help."""


@dataclass(frozen=True)
class Write:
    key: str
    record: tuple[str, str] | None
    """What the write replaced. None for a new record, which replaces nothing."""
    response: Any


class TaskSession:
    def __init__(self, dispatch: Callable[[Any], Any], log: logging.Logger):
        self._dispatch = dispatch
        self._log = log
        self._is_public = True  # until the API says who the user is
        self._writes: list[Write] = []
        self._repeatable: list[Write] = []
        self.answered = False

    def who_am_i(self) -> dev.Resp_WhoAmI:
        about = self.dispatch(dev.Req_WhoAmI())
        self._is_public = about.is_public
        return about

    def begin_attempt(self) -> None:
        """Remember earlier writes, so a corrected program does not apply them again.

        Only the last write to a record is still in effect. An older one has to be sent again.
        """
        last = {write.record: write for write in self._writes}
        self._repeatable = [
            write for write in self._writes if write.record is None or last[write.record] is write
        ]

    @property
    def completed_writes(self) -> list[str]:
        return [write.key for write in self._writes]

    def dispatch(self, request: Any) -> Any:
        if self.answered:
            raise RuntimeError("The task already has an answer")
        check_guest_access(request, is_public=self._is_public)
        if isinstance(request, PAGED_REQUESTS):
            request.limit = min(request.limit, MAX_PAGE_SIZE)
        if isinstance(request, dev.Req_ProvideAgentResponse):
            self.answered = True  # also if the response is lost
            try:
                return self._send_once(request)
            except ApiException:
                self.answered = False
                raise
        if not isinstance(request, WRITE_REQUESTS):
            return self._send(request)

        # The key is what the program asked for, before missing fields are filled in.
        key = f"{type(request).__name__}{request.model_dump_json(exclude_unset=True)}"
        for write in self._repeatable:
            if write.key == key:
                self._log.info("REPEATED WRITE SKIPPED %s", key)
                self._repeatable.remove(write)
                return write.response
        complete_partial_update(self._send, request)
        response = self._send_once(request)
        record = _replaced_record(request)
        self._writes.append(Write(key, record, response))
        self._repeatable = [
            write for write in self._repeatable if write.record is None or write.record != record
        ]
        return response

    def _send_once(self, request: Any) -> Any:
        """Sending a write again could log the same hours twice, so a lost response ends the task."""
        try:
            return self._send(request)
        except Exception as error:
            if isinstance(error, ApiException) and 400 <= error.api_error.status < 500:
                raise  # refused, so nothing was saved
            raise BrokenApiError(
                f"{type(request).__name__} may have been saved: {error}"
            ) from error

    def _send(self, request: Any) -> Any:
        name = type(request).__name__
        self._log.info("REQUEST %s %s", name, request.model_dump_json(exclude_none=True))
        try:
            response = self._dispatch(request)
        except Exception as error:
            self._log.info("API ERROR %s", error)
            raise
        if response is None and not isinstance(request, dev.Req_ProvideAgentResponse):
            raise BrokenApiError(f"No response to {name}")
        self._log.info("RESPONSE %s", response)
        return response


def _replaced_record(request: Any) -> tuple[str, str] | None:
    if isinstance(request, dev.Req_LogTimeEntry):
        return None
    if isinstance(request, dev.Req_UpdateEmployeeInfo):
        return type(request).__name__, request.employee
    if isinstance(request, dev.Req_UpdateWiki):
        return type(request).__name__, request.file
    return type(request).__name__, request.id
