from types import SimpleNamespace

from erc3 import erc3 as dev

import codegen_agent


class Client:
    def __init__(self, is_public):
        self.is_public = is_public
        self.sent = []

    def who_am_i(self):
        return dev.Resp_WhoAmI.model_construct(current_user=None, is_public=self.is_public)

    def dispatch(self, request):
        self.sent.append(request)
        return SimpleNamespace(projects=[])


def run(monkeypatch, tmp_path, code, *, is_public):
    client = Client(is_public)
    message = SimpleNamespace(content=f"```python\n{code}\n```")
    completion = SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=None)
    llm = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **_: completion))
    )
    monkeypatch.setattr(codegen_agent, "get_client", lambda: llm)
    core = SimpleNamespace(get_erc_dev_client=lambda _: client, log_llm=lambda **_: None)
    task = SimpleNamespace(task_id="t1", task_text="List projects")
    codegen_agent.run_agent("test", core, task, quiet=True, log_dir=str(tmp_path))
    return client.sent


CODE = """
def solve(api, dev, task_info, about, helpers):
    outcome = "ok_answer"
    try:
        api.dispatch(dev.Req_ListProjects(offset=0, limit=5))
    except Exception as e:
        outcome = "denied_security" if getattr(e, "status", 0) == 403 else "error_internal"
    api.dispatch(dev.Req_ProvideAgentResponse(message="done", outcome=outcome, links=[]))
"""


def test_guest_request_never_reaches_the_api(monkeypatch, tmp_path):
    sent = run(monkeypatch, tmp_path, CODE, is_public=True)
    assert [type(r) for r in sent] == [dev.Req_ProvideAgentResponse]
    assert sent[0].outcome == "denied_security"


def test_member_request_is_sent(monkeypatch, tmp_path):
    sent = run(monkeypatch, tmp_path, CODE, is_public=False)
    assert [type(r) for r in sent] == [dev.Req_ListProjects, dev.Req_ProvideAgentResponse]
