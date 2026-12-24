from functools import partial
from types import SimpleNamespace

import pytest
from erc3 import ApiError, ApiException
from erc3 import erc3 as dev

import codegen_agent
import program_process
from codegen_agent import extract_code

ANSWER = 'api.dispatch(dev.Req_ProvideAgentResponse(message="done", outcome="ok_answer", links=[]))'
UPDATE = 'api.dispatch(dev.Req_UpdateProjectStatus(id="p1", status="{}"))'
PROJECT = {
    "found": True,
    "project": {
        "id": "p1",
        "name": "Проект",
        "description": "",
        "customer": "c1",
        "status": "active",
        "team": [{"employee": "emp_1", "time_slice": 0.5, "role": "Lead"}],
    },
}
SEARCH = 'api.dispatch(dev.Req_SearchProjects(query="x", limit=50, offset=0))'
LIST = "api.dispatch(dev.Req_ListProjects(limit=50, offset=0))"


def program(*lines):
    body = "\n".join(f"    {line}" for line in lines)
    return f"```python\ndef solve(api, dev, task_info, about, helpers):\n{body}\n```"


class Client:
    def __init__(self, is_public=False, response=True, user=None):
        self.is_public = is_public
        self.user = user
        self.response = response
        self.sent = []

    def who_am_i(self):
        return dev.Resp_WhoAmI.model_construct(current_user=self.user, is_public=self.is_public)

    def dispatch(self, request):
        self.sent.append(request)
        return dev.Resp_ProjectSearchResults(projects=[], next_offset=-1) if self.response else None


@pytest.fixture
def run(monkeypatch, tmp_path):
    def run(client, *replies):
        prompts, remaining = [], list(replies)

        def create(messages, **_):
            prompts.append(messages[-1]["content"])
            message = SimpleNamespace(content=remaining.pop(0))
            usage = SimpleNamespace(
                prompt_tokens=1, completion_tokens=1, prompt_tokens_details=None
            )
            return SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=usage)

        llm = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
        monkeypatch.setattr(codegen_agent, "get_client", lambda: llm)

        def dispatch(request):
            known = isinstance(request, dev.Req_WhoAmI)
            return client.who_am_i() if known else client.dispatch(request)

        api = SimpleNamespace(dispatch=dispatch)
        core = SimpleNamespace(get_erc_dev_client=lambda _: api, log_llm=lambda **_: None)
        task = SimpleNamespace(task_id=tmp_path.name, task_text="Do {this}")
        codegen_agent.run_agent("test", core, task, tmp_path)
        assert not remaining
        return prompts

    return run


def kinds(client):
    return [type(request).__name__.removeprefix("Req_") for request in client.sent]


def test_a_task_of_an_unknown_user_is_answered(run):
    class Unknown(Client):
        def who_am_i(self):
            return None

    client = Unknown()
    run(client)
    assert kinds(client) == ["ProvideAgentResponse"]
    assert client.sent[0].outcome == "error_internal"


def test_requests_are_sent_with_the_allowed_page_size(run):
    client = Client()
    run(client, program(SEARCH, LIST, ANSWER))
    assert kinds(client) == ["SearchProjects", "ListProjects", "ProvideAgentResponse"]
    assert [request.limit for request in client.sent[:2]] == [5, 5]


def test_guest_request_never_reaches_the_api(run):
    client = Client(is_public=True)
    run(client, *[program(SEARCH, ANSWER)] * codegen_agent.MAX_ATTEMPTS)
    assert kinds(client) == ["ProvideAgentResponse"]
    assert client.sent[0].outcome == "denied_security"


def test_write_is_not_repeated_after_a_failed_attempt(run):
    client, update = Client(), UPDATE.format("paused")
    prompts = run(client, program(update, "1 / 0"), program(update, ANSWER))
    assert kinds(client) == ["UpdateProjectStatus", "ProvideAgentResponse"]
    assert "ZeroDivisionError" in prompts[1]
    assert "already saved" in prompts[1]


def test_two_equal_writes_in_one_program_are_both_sent(run):
    client, update = Client(), UPDATE.format("paused")
    run(client, program(update, update, ANSWER))
    assert kinds(client).count("UpdateProjectStatus") == 2


def test_different_write_after_a_failed_attempt_is_sent(run):
    client = Client()
    first, second = UPDATE.format("paused"), UPDATE.format("active")
    run(client, program(first, "1 / 0"), program(first, second, ANSWER))
    assert [r.status for r in client.sent[:-1]] == ["paused", "active"]


def test_error_after_the_answer_does_not_start_another_attempt(run):
    client = Client()
    run(client, program(ANSWER, "1 / 0"))
    assert kinds(client) == ["ProvideAgentResponse"]


def test_task_is_answered_once(run):
    client = Client()
    run(client, program(ANSWER, ANSWER))
    assert kinds(client) == ["ProvideAgentResponse"]


def test_missing_answer_is_sent_back_to_the_model(run):
    client = Client()
    prompts = run(client, program("pass"), program(ANSWER))
    assert "without Req_ProvideAgentResponse" in prompts[1]


def test_broken_api_ends_the_task_at_once(run):
    client = Client(response=False)
    run(client, program(SEARCH, ANSWER))
    assert client.sent[-1].outcome == "error_internal"


def test_a_program_cannot_hide_a_broken_api(run):
    client = Client(response=False)
    run(client, program(f"try: {SEARCH}", "except Exception: pass", ANSWER))
    assert client.sent[-1].outcome == "error_internal"


def test_no_access_before_the_first_attempt_is_a_refusal(run):
    class Forbidden(Client):
        def dispatch(self, request):
            if isinstance(request, dev.Req_GetEmployee):
                raise ApiException(ApiError(status=403, error="no access", code="forbidden"))
            return super().dispatch(request)

    client = Forbidden(user="emp_1")
    run(client)
    assert client.sent[-1].outcome == "denied_security"


def test_broken_api_before_the_first_attempt_is_answered(run):
    client = Client(response=False, user="emp_1")
    run(client)
    assert kinds(client) == ["GetEmployee", "ProvideAgentResponse"]
    assert client.sent[-1].outcome == "error_internal"


def test_replaced_write_is_sent_again(run):
    client = Client()
    paused, active = UPDATE.format("paused"), UPDATE.format("active")
    run(client, program(paused, active, "1 / 0"), program(paused, ANSWER))
    assert [r.status for r in client.sent[:-1]] == ["paused", "active", "paused"]


def test_write_replaced_in_this_attempt_is_sent_again(run):
    client = Client()
    paused, active = UPDATE.format("paused"), UPDATE.format("active")
    run(client, program(paused, "1 / 0"), program(active, paused, ANSWER))
    assert [r.status for r in client.sent[:-1]] == ["paused", "active", "paused"]


def test_disallowed_import_fails(run):
    client = Client()
    prompts = run(client, program("import os"), program("import re", ANSWER))
    assert "Import 'os' is not allowed" in prompts[1]


def test_code_is_extracted_from_the_reply():
    assert extract_code("Here:\n```python\nx = 1\n```\nDone") == "x = 1\n"
    assert extract_code("```\nx = 1\n```") == "x = 1\n"
    assert extract_code("Here: ```python\nx = 1```") == "x = 1"
    assert extract_code("```python\nx = 1\n```. Done") == "x = 1\n"
    fence_in_a_string = "text = '```'\nx = 1\n"
    assert extract_code(f"```python\n{fence_in_a_string}```\nDone") == fence_in_a_string
    assert extract_code("x = 1") == "x = 1"
    plan = "```text\nsearch first\n```\n"
    assert extract_code(plan + "```python\nx = 1\n```") == "x = 1\n"


def test_program_cannot_reach_around_the_checks(run):
    """It has the same objects as before, but the real connection is in another process."""
    around = "api.dispatch.__func__.__globals__['Api'].dispatch(api, dev.Req_GetEmployee(id='ceo'))"
    client = Client(is_public=True)
    run(client, program(around), program(ANSWER))
    assert kinds(client) == ["ProvideAgentResponse"]


def test_program_does_not_see_the_keys(run, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "secret")
    prompts = run(
        Client(),
        program("import re", "raise ValueError(dict(re.enum.sys.modules['os'].environ))"),
        program(ANSWER),
    )
    assert "ValueError" in prompts[1]
    assert "OPENAI_API_KEY" not in prompts[1]


def test_endless_program_is_stopped(run, monkeypatch):
    limited = partial(program_process.run_program, timeout_seconds=5)
    monkeypatch.setattr(codegen_agent, "run_program", limited)
    prompts = run(Client(), program("while True: pass"), program(ANSWER))
    assert "took too long" in prompts[1]


def test_printing_and_exiting_do_not_confuse_the_protocol(run):
    prompts = run(Client(), program("print('{}')", "raise SystemExit"), program(ANSWER))
    assert "ended without a result" in prompts[1]


def test_program_can_handle_an_api_error(run):
    class Failing(Client):
        def dispatch(self, request):
            if isinstance(request, dev.Req_GetProject):
                raise ApiException(ApiError(status=404, error="no project", code="not_found"))
            return super().dispatch(request)

    client = Failing()
    read = "try: api.dispatch(dev.Req_GetProject(id='x'))"
    run(
        client,
        program(read, f"except ApiException as e: assert e.api_error.status == 404; {ANSWER}"),
    )
    assert kinds(client) == ["ProvideAgentResponse"]


def test_requests_and_responses_survive_the_way_between_processes(run):
    class Company(Client):
        def dispatch(self, request):
            super().dispatch(request)
            if isinstance(request, dev.Req_GetProject):
                return dev.Resp_GetProject.model_validate(PROJECT)
            return dev.Resp_ProvideAgentResponse()

    client = Company()
    run(
        client,
        program(
            "p = api.dispatch(dev.Req_GetProject(id='p1')).project",
            "api.dispatch(dev.Req_UpdateProjectTeam(id=p.id, team=p.team))",
            "link = dev.AgentLink(kind='project', id=p.id)",
            "api.dispatch(dev.Req_ProvideAgentResponse(message=p.name, outcome='ok_answer', links=[link]))",
        ),
    )
    update, answer = client.sent[-2:]
    assert update.model_fields_set == {"id", "team"}
    assert update.team[0].employee == "emp_1"
    assert (answer.message, answer.links[0].id) == ("Проект", "p1")


def test_a_write_without_a_response_is_not_sent_again(run):
    class Dropped(Client):
        def dispatch(self, request):
            super().dispatch(request)
            if isinstance(request, dev.Req_UpdateProjectStatus):
                raise ConnectionError("connection lost")

    client = Dropped()
    run(client, program(f"try: {UPDATE.format('paused')}", "except Exception: pass", ANSWER))
    assert kinds(client) == ["UpdateProjectStatus", "ProvideAgentResponse"]
    assert client.sent[-1].outcome == "error_internal"


def test_an_answer_without_a_response_is_not_given_again(run):
    class Dropped(Client):
        def dispatch(self, request):
            super().dispatch(request)
            raise ConnectionError("connection lost")

    client = Dropped()
    run(client, program(f"try: {ANSWER}", "except Exception: pass"))
    assert kinds(client) == ["ProvideAgentResponse"]


def test_a_refused_write_can_be_corrected(run):
    class Strict(Client):
        def dispatch(self, request):
            super().dispatch(request)
            if getattr(request, "status", None) == "paused":
                raise ApiException(ApiError(status=400, error="bad status", code="invalid"))
            return dev.Resp_ProvideAgentResponse()

    client = Strict()
    prompts = run(
        client, program(UPDATE.format("paused")), program(UPDATE.format("active"), ANSWER)
    )
    assert "bad status" in prompts[1]
    assert [r.status for r in client.sent[:-1]] == ["paused", "active"]


def test_a_list_changed_in_place_is_sent(run):
    client = Client()
    run(
        client,
        program(
            "r = dev.Req_UpdateProjectTeam(id='p1')",
            "r.team.append(dev.Workload(employee='emp_1', time_slice=0.5, role='Lead'))",
            "api.dispatch(r)",
            ANSWER,
        ),
    )
    assert client.sent[0].team[0].employee == "emp_1"


def test_a_refused_answer_can_be_corrected(run):
    class Strict(Client):
        def dispatch(self, request):
            super().dispatch(request)
            if request.message == "bad":
                raise ApiException(ApiError(status=400, error="bad message", code="invalid"))
            return dev.Resp_ProvideAgentResponse()

    client = Strict()
    prompts = run(client, program(ANSWER.replace("done", "bad")), program(ANSWER))
    assert "bad message" in prompts[1]
    assert [answer.message for answer in client.sent] == ["bad", "done"]
