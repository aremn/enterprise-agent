from types import SimpleNamespace

from erc3 import erc3 as dev

from smart_helpers import SmartHelpers


class Api:
    """Search finds a project whose team does not include the current user."""

    def dispatch(self, request):
        team = [SimpleNamespace(employee="other")]
        project = SimpleNamespace(id="secret", name="Secret project", status="active", team=team)
        if isinstance(request, dev.Req_SearchProjects):
            return SimpleNamespace(projects=[project])
        return SimpleNamespace(project=project)


def find(**kwargs):
    helpers = SmartHelpers(Api(), dev)
    helpers.set_context(SimpleNamespace(current_user="member", is_public=False))
    return helpers.find_project("secret", **kwargs)


def test_access_filter_does_not_fall_back_to_unfiltered_results():
    assert find(require_current_user_member=True) is None
    assert find(require_employee_id="member") is None


def test_unfiltered_search_still_works():
    assert find().id == "secret"
