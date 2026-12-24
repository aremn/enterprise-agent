import argparse
import json
import logging
import time
from pathlib import Path

from erc3 import ERC3

from codegen_agent import run_agent
from llm_client import get_client

LOGS = Path(__file__).parent / "logs" / "runs"

logger = logging.getLogger(__name__)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the agent on an ERC3 benchmark.")
    parser.add_argument("--model", default="gpt-5.1")
    parser.add_argument("--benchmark", default="erc3-prod")
    parser.add_argument("--workspace", default="my")
    parser.add_argument("--specs", default="", help="comma-separated spec ids, default all")
    parser.add_argument("--flags", default="compete_accuracy", help="comma-separated flags")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")

    get_client()  # A missing key must stop the run before a session is opened and scored.
    core = ERC3()
    session_id = core.start_session(
        benchmark=args.benchmark,
        workspace=args.workspace,
        name=f"Enterprise agent ({args.model})",
        architecture="Python code generation with OpenAI",
        flags=split(args.flags),
    ).session_id
    tasks = core.session_status(session_id).tasks
    if specs := split(args.specs):
        tasks = [task for task in tasks if task.spec_id in specs]
    run_dir = LOGS / f"session-{session_id}"
    run_dir.mkdir(parents=True)

    for task in tasks:
        started = time.monotonic()
        core.start_task(task)
        try:
            run_agent(args.model, core, task, run_dir)
        except Exception:
            # The benchmark still has to score this task and the ones after it.
            logger.exception("Task %s failed", task.task_id)
        evaluation = core.complete_task(task).eval
        result = {
            "task_id": task.task_id,
            "spec_id": task.spec_id,
            "task_text": task.task_text,
            "score": evaluation.score if evaluation else None,
            "duration_sec": round(time.monotonic() - started, 2),
            "eval_logs": evaluation.logs if evaluation else None,
        }
        logger.info("%s %s score=%s", task.task_id, task.spec_id, result["score"])
        with (run_dir / "tasks.jsonl").open("a", encoding="utf-8") as file:
            file.write(json.dumps(result, ensure_ascii=False) + "\n")
    core.submit_session(session_id)


def split(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


if __name__ == "__main__":
    main()
