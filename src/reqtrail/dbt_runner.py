"""Run dbt in its own process: python -m reqtrail.dbt_runner <dbt args>."""

import multiprocessing.context
import sys
import threading
from typing import Any


def _use_thread_locks_without_semaphores() -> None:
    """AWS Lambda has no /dev/shm, so multiprocessing locks cannot be created there.

    dbt only shares these locks between threads, so thread locks are equivalent.
    """
    try:
        multiprocessing.get_context().Lock()
    except OSError:
        base: Any = multiprocessing.context.BaseContext
        base.Lock = lambda self: threading.Lock()
        base.RLock = lambda self: threading.RLock()


def main() -> None:
    _use_thread_locks_without_semaphores()
    from dbt.cli.main import dbtRunner

    result = dbtRunner().invoke(sys.argv[1:])
    if result.exception:
        print(result.exception, file=sys.stderr)
    sys.exit(0 if result.success else 1)


if __name__ == "__main__":
    main()
