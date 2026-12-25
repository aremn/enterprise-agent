from types import SimpleNamespace

import pytest
from erc3 import erc3 as dev

from smart_helpers import SmartHelpers

MINE = dev.ProjectBrief(id="p_mine", name="Line Three", customer="c", status="active")
OTHER = dev.ProjectBrief(id="p_other", name="Line Three CV", customer="c", status="active")
TEAMS = {"p_mine": ["me", "felix"], "p_other": ["felix"]}


class Api:
    def dispatch(self, request):
        if isinstance(request, dev.Req_SearchCustomers):
            return SimpleNamespace(companies=[], next_offset=-1)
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


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("Line CV", "CV Line"),
        ("the CV Line project", "CV Line"),
        ("Line 2 CV", "CV Line 2"),
        ("a Line CV", "CV Line"),
    ],
)
def test_a_name_with_more_of_the_query_and_nothing_else_wins(query, expected):
    names = ("CV", "CV Line 2", "CV Line")
    api = company([project(f"p{i}", name, "me") for i, name in enumerate(names)])
    assert helpers(api).find_project(query).name == expected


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


def company(projects=(), employees=(), customers=()):
    """An API that matches a query as one phrase and returns one record per page."""

    def dispatch(request):
        if isinstance(request, dev.Req_GetProject):
            return SimpleNamespace(project=next(p for p in projects if p.id == request.id))
        if isinstance(request, dev.Req_SearchProjects):
            name, records = "projects", projects
            records = [p for p in records if request.include_archived or p.status != "archived"]
            if request.customer_id:
                records = [p for p in records if p.customer == request.customer_id]
        elif isinstance(request, dev.Req_SearchCustomers):
            name, records = "companies", customers
        else:
            name, records = "employees", employees
        found = [r for r in records if request.query.lower() in r.name.lower()]
        more = request.offset + 1 < len(found)
        page = found[request.offset : request.offset + 1]
        return SimpleNamespace(**{name: page}, next_offset=request.offset + 1 if more else -1)

    return SimpleNamespace(dispatch=dispatch)


def project(id, name, *team, status="active", customer=""):
    members = [SimpleNamespace(employee=member) for member in team]
    return SimpleNamespace(id=id, name=name, status=status, team=members or None, customer=customer)


def test_match_on_a_later_page_is_found():
    others = [project(f"p{i}", f"Line {i}") for i in range(7)]
    api = company([*others, project("mine", "Line 8", "me")])
    assert helpers(api).find_project("Line", require_current_user_member=True).id == "mine"


def test_active_project_of_others_does_not_hide_own_archived_one():
    api = company(
        [
            project("other", "CV Line 2", "felix"),
            project("mine", "CV Line", "me", status="archived"),
        ]
    )
    assert helpers(api).find_project("CV Line", require_current_user_member=True).id == "mine"


def test_other_teams_phrase_match_does_not_block_word_search():
    api = company([project("other", "CV Line", "felix"), project("mine", "Line for CV", "me")])
    assert helpers(api).find_project("CV Line", require_current_user_member=True).id == "mine"


def test_other_teams_word_match_does_not_block_customer_search():
    api = company(
        [
            project("other", "Nordic Logistics Old", "felix"),
            project("unrelated", "QC Pipeline", "me", customer="elsewhere"),
            project("mine", "QC Pipeline", "me", customer="nordic"),
        ],
        customers=[SimpleNamespace(id="nordic", name="Nordic Logistics")],
    )
    result = helpers(api).find_project("Nordic Logistics", require_current_user_member=True)
    assert result.id == "mine"


def test_employee_is_found_by_reordered_name_but_not_by_surname_of_another():
    people = [
        SimpleNamespace(name=name, email=f"{name.split()[0].lower()}@example.com")
        for name in ("Anna Weber", "Felix Weber")
    ]
    find = helpers(company(employees=people)).find_employee
    assert find("Weber Felix").name == "Felix Weber"
    assert find("Ghost Weber") is None


def test_the_domain_of_an_email_is_not_a_name():
    people = [
        SimpleNamespace(name="Anna Weber", email="anna@felix.com"),
        SimpleNamespace(name="Felix Weber", email="felix@company.com"),
    ]
    find = helpers(company(employees=people)).find_employee
    assert find("Weber Felix").name == "Felix Weber"


def test_the_whole_name_is_a_better_match_than_a_similar_id():
    projects = [project("cv_line", "CV Line", "me"), project("p2", "CV Line 2", "me")]
    assert helpers(company(projects)).find_project("Line 2 CV").id == "p2"
