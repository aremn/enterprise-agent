"""Search helpers offered to generated code.

API errors are not caught here: "the search failed" must not look like "nothing was found".
"""

import re
from typing import Any


class SmartHelpers:
    def __init__(self, api: Any, dev: Any):
        self.api = api
        self.dev = dev
        self._current_user: str | None = None

    def set_context(self, about: Any) -> None:
        self._current_user = about.current_user

    def find_project(
        self,
        query: str,
        *,
        require_current_user_member: bool = False,
        require_employee_id: str | None = None,
        customer_first: bool = True,
    ) -> Any | None:
        """Return the best match, or None if the required people are on none of the matches."""
        query = query.strip()
        if not query:
            return None
        words = set(re.findall(r"\w+", query.lower()))

        def allowed(projects: list[Any]) -> list[Any]:
            return self._filter_projects_by_access(
                list({project.id: project for project in projects}.values()),
                require_current_user=require_current_user_member,
                require_employee_id=require_employee_id,
            )

        # Someone else's active project must not hide the user's archived one.
        if projects := allowed(self._search_projects(query, include_archived=False)):
            return max(projects, key=lambda project: _score(words, project))

        projects = allowed(self._search_projects(query, include_archived=True))
        if not projects:
            found = []
            for word in sorted(words, key=lambda word: (-len(word), word)):
                if len(word) == 1:
                    break
                found += self._search_projects(word, include_archived=True)
            projects = allowed(found)
        if not projects and customer_first and (customer := self.find_customer(query)):
            projects = allowed(
                self._search_projects("", customer_id=customer.id, include_archived=True)
            )

        return max(projects, key=lambda project: _score(words, project), default=None)

    def find_employee(self, query: str) -> Any | None:
        query = query.strip()
        if not query:
            return None
        found = self._search_employees(query)
        for employee in found:
            if query.lower() in (employee.name.lower(), employee.email.lower()):
                return employee
        if found:
            return found[0]
        # Word order may differ, but a shared surname alone is a different person.
        words = re.findall(r"\w+", query.lower())
        for word in words:
            for employee in self._search_employees(word):
                if set(words) <= set(re.findall(r"\w+", employee.name.lower())):
                    return employee
        return None

    def find_customer(self, query: str) -> Any | None:
        if not query:
            return None
        found = self._get_all_pages(self.dev.Req_SearchCustomers, "companies", query=query)
        for customer in found:
            if customer.name.lower() == query.lower():
                return customer
        return found[0] if found else None

    def list_employee_projects(self, employee_id: str, include_archived: bool = True) -> list[Any]:
        if not employee_id:
            return []
        return self._get_all_pages(
            self.dev.Req_SearchProjects,
            "projects",
            query="",
            customer_id="",
            team=self.dev.ProjectTeamFilter(employee_id=employee_id, role=None, min_time_slice=0.0),
            include_archived=include_archived,
        )

    def _get_all_pages(self, request_cls: Any, list_attr: str, **kwargs: Any) -> list[Any]:
        """The prompt offers this method to generated code by name."""
        items: list[Any] = []
        offset: int | None = 0
        while offset is not None and offset >= 0:
            page = self.api.dispatch(request_cls(**{**kwargs, "limit": 5, "offset": offset}))
            items += getattr(page, list_attr) or []
            offset = page.next_offset
        return items

    def _filter_projects_by_access(
        self,
        projects: list[Any],
        require_current_user: bool = False,
        require_employee_id: str | None = None,
    ) -> list[Any]:
        if not (require_current_user or require_employee_id):
            return projects
        required = set()
        if require_current_user:
            required.add(self._current_user)
        if require_employee_id:
            required.add(require_employee_id)
        allowed = []
        for project in projects:
            details = self.api.dispatch(self.dev.Req_GetProject(id=project.id)).project
            if details and required <= {member.employee for member in details.team or []}:
                allowed.append(details)
        return allowed

    def _search_projects(
        self, query: str, *, include_archived: bool, customer_id: str = ""
    ) -> list[Any]:
        return self._get_all_pages(
            self.dev.Req_SearchProjects,
            "projects",
            query=query,
            customer_id=customer_id,
            include_archived=include_archived,
        )

    def _search_employees(self, query: str) -> list[Any]:
        return self._get_all_pages(
            self.dev.Req_SearchEmployees,
            "employees",
            query=query,
            location="",
            department="",
            manager="",
        )


def _score(words: set[str], project: Any) -> tuple[bool, int]:
    """The same words in any order come first, whatever the ids of the other projects contain."""
    name, project_id = project.name.lower(), project.id.lower()
    name_words = set(re.findall(r"\w+", name))
    # One letter or digit is part of almost any name, so it counts only as a whole word.
    score = sum(
        4 * (word in (name if len(word) > 1 else name_words))
        + 2 * (len(word) > 1 and word in project_id)
        for word in words
    )
    # "CV Line" is a better match for "the CV Line project" than "CV Line 2" is.
    nothing_extra = name_words <= words
    return name_words == words, score + 5 * nothing_extra + (project.status == "active")
