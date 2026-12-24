from types import SimpleNamespace

import pytest
from erc3 import erc3 as dev

from request_guards import GuestAccessError, check_guest_access, complete_partial_update

EMPLOYEE = SimpleNamespace(
    notes="note",
    salary=100,
    skills=[dev.SkillLevel(name="python", level=5)],
    wills=[],
    location="Vienna",
    department="AI",
)


def current_record(_):
    return SimpleNamespace(employee=EMPLOYEE)


def test_salary_update_keeps_the_other_fields():
    request = dev.Req_UpdateEmployeeInfo(employee="e1", salary=200)
    complete_partial_update(current_record, request)
    assert request.salary == 200
    assert request.skills == EMPLOYEE.skills
    assert request.location == "Vienna"


def test_explicit_empty_list_is_respected():
    request = dev.Req_UpdateEmployeeInfo(employee="e1", skills=[])
    complete_partial_update(current_record, request)
    assert request.skills == []


def test_update_is_blocked_when_the_current_record_cannot_be_read():
    def unavailable(_):
        raise ConnectionError("API down")

    with pytest.raises(ConnectionError):
        complete_partial_update(unavailable, dev.Req_UpdateProjectTeam(id="p1"))
    with pytest.raises(LookupError):
        complete_partial_update(
            lambda _: SimpleNamespace(project=None), dev.Req_UpdateProjectTeam(id="p1")
        )


def test_guest_can_only_identify_and_respond():
    check_guest_access(dev.Req_WhoAmI(), is_public=True)
    check_guest_access(dev.Req_ListProjects(offset=0, limit=5), is_public=False)
    with pytest.raises(GuestAccessError):
        check_guest_access(dev.Req_ListProjects(offset=0, limit=5), is_public=True)
