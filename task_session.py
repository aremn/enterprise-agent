"""One task's connection to the company API. Generated code can only reach it through dispatch."""

import logging
from collections import defaultdict
from collections.abc import Callable
from typing import Any

from erc3 import erc3 as dev

from request_guards import check_guest_access, complete_partial_update

MAX_PAGE_SIZE = 5
PAGED_REQUESTS = (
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
    """The API returned nothing. Another attempt cannot help."""


class TaskSession:
    def __init__(self, dispatch: Callable[[Any], Any], log: logging.Logger, *, is_public: bool):
        self._dispatch = dispatch
        self._log = log
        self._is_public = is_public
        self._writes: list[tuple[str, Any]] = []
        self._repeatable: dict[str, list[Any]] = {}
        self.answered = False

    def begin_attempt(self) -> None:
        """Remember earlier writes, so a corrected program does not apply them again."""
        self._repeatable = defaultdict(list)
        for key, response in self._writes:
            self._repeatable[key].append(response)

    @property
    def completed_writes(self) -> list[str]:
        return [key for key, _ in self._writes]

    def dispatch(self, request: Any) -> Any:
        if self.answered:
            raise RuntimeError("The task already has an answer")
        check_guest_access(request, is_public=self._is_public)
        if isinstance(request, PAGED_REQUESTS):
            request.limit = min(request.limit, MAX_PAGE_SIZE)
        if not isinstance(request, WRITE_REQUESTS):
            response = self._send(request)
            self.answered = isinstance(request, dev.Req_ProvideAgentResponse)
            return response

        # The key is what the program asked for, before missing fields are filled in.
        key = f"{type(request).__name__}{request.model_dump_json(exclude_unset=True)}"
        if self._repeatable.get(key):
            self._log.info("REPEATED WRITE SKIPPED %s", key)
            return self._repeatable[key].pop(0)
        complete_partial_update(self._send, request)
        response = self._send(request)
        self._writes.append((key, response))
        return response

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
