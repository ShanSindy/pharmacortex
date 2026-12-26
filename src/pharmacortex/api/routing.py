"""No request holds a pooled database connection across a thread hop.

FastAPI closes a request's session after the response has been sent, and first validates a plain endpoint's result on another worker thread. A request would
wait for that thread while holding its connection, and under load every thread can be waiting for a connection: nothing moves until the pool times out. So the
session is closed by the endpoint's own thread, as soon as the endpoint returns or raises."""
import functools
import inspect
from collections.abc import Callable
from typing import Any

from fastapi.routing import APIRoute
from sqlalchemy.orm import Session


class ReleasingRoute(APIRoute):
    def __init__(self, path: str, endpoint: Callable[..., Any], **kwargs: Any) -> None:
        if inspect.iscoroutinefunction(endpoint):      # the wrapper would close the session before the body had run
            raise TypeError(f"{path}: ReleasingRoute takes plain functions only")

        @functools.wraps(endpoint)
        def release(*args: Any, **values: Any) -> Any:
            try:
                return endpoint(*args, **values)
            finally:
                for value in values.values():
                    if isinstance(value, Session):
                        value.close()      # uncommitted work is rolled back, exactly as when the dependency closed it

        super().__init__(path, release, **kwargs)
