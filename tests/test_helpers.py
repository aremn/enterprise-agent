from types import SimpleNamespace

import pytest
from erc3 import erc3 as dev

from smart_helpers import SmartHelpers

MINE = dev.ProjectBrief(id="p_mine", name="Line Three", customer="c", status="active")
OTHER = dev.ProjectBrief(id="p_other", name="Line Three CV", customer="c", status="active")
TEAMS = {"p_mine": ["me", "felix"], "p_other": ["felix"]}


class Api:
    def dispatch(self, request):
        if isinstance(request, dev.Req_SearchProjects):
            page = [MINE, OTHER][request.offset : request.offset + 1]
            next_offset = request.offset + 1 if request.offset == 0 else -1
            projects = page if request.team else [MINE, OTHER]
            return dev.Resp_ProjectSearchResults(projects=projects, next_offset=next_offset)
        team = [
            dev.Workload(employee=name, time_slice=0.5, role="Engineer")
            for name in TEAMS.get(request.id, [])
        ]
        return SimpleNamespace(
            project=SimpleNamespace(**vars(MINE) | {"id": request.id}, team=team)
        )


def helpers(api=None, user="me"):
    result = SmartHelpers(api or Api(), dev)
    result.set_context(SimpleNamespace(current_user=user))
    return result


def test_best_name_match_wins():
    assert helpers().find_project("Line Three CV").id == "p_other"


def test_only_projects_of_the_required_people_are_returned():
    find = helpers().find_project
    assert find("Line Three CV", require_current_user_member=True).id == "p_mine"
    assert (
        find("Line", require_current_user_member=True, require_employee_id="felix").id == "p_mine"
    )
    assert find("Line", require_employee_id="stranger") is None


def test_unknown_user_gets_no_projects():
    assert helpers(user=None).find_project("Line", require_current_user_member=True) is None


def test_all_pages_are_read():
    projects = helpers().list_employee_projects("felix")
    assert [project.id for project in projects] == ["p_mine", "p_other"]


def test_api_failure_is_not_reported_as_nothing_found():
    def fail(_):
        raise ConnectionError("API down")

    broken = helpers(SimpleNamespace(dispatch=fail))
    for search in (broken.find_project, broken.find_employee, broken.find_customer):
        with pytest.raises(ConnectionError):
            search("Line")
