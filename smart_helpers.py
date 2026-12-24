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
        self._projects: dict[str, Any] = {}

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
        words = {word.lower() for word in re.findall(r"\w{2,}", query)}

        found = self._search_projects(query, include_archived=False)
        found = found or self._search_projects(query, include_archived=True)
        if not found:
            for word in sorted(words, key=lambda word: (-len(word), word)):
                found += self._search_projects(word, include_archived=True)
        if not found and customer_first and (customer := self.find_customer(query)):
            found = self._search_projects("", customer_id=customer.id, include_archived=True)

        projects = self._filter_projects_by_access(
            list({project.id: project for project in found}.values()),
            require_current_user=require_current_user_member,
            require_employee_id=require_employee_id,
        )
        return max(projects, key=lambda project: _score(words, project), default=None)

    def find_employee(self, query: str) -> Any | None:
        query = query.strip()
        if not query:
            return None
        found = self._search_employees(query)
        if not found:
            for word in re.findall(r"\w+", query):
                found += self._search_employees(word)
        for employee in found:
            if query.lower() in (employee.name.lower(), employee.email.lower()):
                return employee
        return found[0] if found else None

    def find_customer(self, query: str) -> Any | None:
        if not query:
            return None
        found = (
            self.api.dispatch(
                self.dev.Req_SearchCustomers(query=query, limit=5, offset=0)
            ).companies
            or []
        )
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
            details = self._load_project_details(project.id)
            if details and required <= {member.employee for member in details.team}:
                allowed.append(details)
        return allowed

    def _load_project_details(self, project_id: str) -> Any | None:
        if project_id not in self._projects:
            response = self.api.dispatch(self.dev.Req_GetProject(id=project_id))
            self._projects[project_id] = response.project
        return self._projects[project_id]

    def _search_projects(
        self, query: str, *, include_archived: bool, customer_id: str = ""
    ) -> list[Any]:
        request = self.dev.Req_SearchProjects(
            query=query,
            customer_id=customer_id,
            include_archived=include_archived,
            limit=5,
            offset=0,
        )
        return list(self.api.dispatch(request).projects or [])

    def _search_employees(self, query: str) -> list[Any]:
        request = self.dev.Req_SearchEmployees(
            query=query, location="", department="", manager="", limit=5, offset=0
        )
        return list(self.api.dispatch(request).employees or [])


def _score(words: set[str], project: Any) -> int:
    name, project_id = project.name.lower(), project.id.lower()
    score = sum(4 * (word in name) + 2 * (word in project_id) for word in words)
    return score + 5 * (name in words) + (project.status == "active")
