"""Helper for the restart test: runs one step of a thread in
a separate Python process against the memory test database.

    python -m tests.phase7_process ask <user_id>
    python -m tests.phase7_process approve <user_id> <thread_id> <request_id> <digest>

Prints one JSON line. The LLM is the deterministic fake.
"""

import importlib
import json
import sys

from config.settings import settings
from mcp_server.client import shutdown_mcp_client
from memory.connection import memory_url
from tests import fakes
from workflows.persistent_runner import EnterpriseRunner


def set_attr(target: str, value):

    module_name, _, attribute = target.rpartition(".")

    setattr(importlib.import_module(module_name), attribute, value)


def main():

    fakes.install(
        set_attr,
        fakes.responses_for(fakes.RESEARCH_PLAN, fakes.RESEARCH_REPORT)
    )

    mode, user_id = sys.argv[1], sys.argv[2]

    with EnterpriseRunner(memory_url(settings.MEMORY_TEST_DB_NAME)) as runner:

        if mode == "ask":

            thread_id = runner.create_thread(user_id, "restart test")

            view = runner.ask(user_id, thread_id, "What is the retention discount?")

            output = {
                "thread_id": thread_id,
                "status": view["status"],
                "request_id": view["pending_approval"]["request_id"],
                "digest": view["pending_approval"]["digest"]
            }

        else:

            thread_id, request_id, digest = sys.argv[3:6]

            view = runner.submit_approval(
                user_id, thread_id, request_id, digest, "approved"
            )

            output = {"status": view["status"], "files": view["files"]}

    print(json.dumps(output))


if __name__ == "__main__":

    try:
        main()
    finally:
        shutdown_mcp_client()
