from types import SimpleNamespace

import pytest
from erc3 import erc3 as dev

import codegen_agent
from codegen_agent import extract_code

ANSWER = 'api.dispatch(dev.Req_ProvideAgentResponse(message="done", outcome="ok_answer", links=[]))'
UPDATE = 'api.dispatch(dev.Req_UpdateProjectStatus(id="p1", status="{}"))'
SEARCH = 'api.dispatch(dev.Req_SearchProjects(query="x", limit=50, offset=0))'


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
        return SimpleNamespace(projects=[]) if self.response else None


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
        core = SimpleNamespace(get_erc_dev_client=lambda _: client, log_llm=lambda **_: None)
        task = SimpleNamespace(task_id=tmp_path.name, task_text="Do {this}")
        codegen_agent.run_agent("test", core, task, tmp_path)
        assert not remaining
        return prompts

    return run


def kinds(client):
    return [type(request).__name__.removeprefix("Req_") for request in client.sent]


def test_requests_are_sent_with_the_allowed_page_size(run):
    client = Client()
    run(client, program(SEARCH, ANSWER))
    assert kinds(client) == ["SearchProjects", "ProvideAgentResponse"]
    assert client.sent[0].limit == 5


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
    assert extract_code("x = 1") == "x = 1"
