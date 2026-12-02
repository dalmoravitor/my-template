"""Project-specific code lives in this package (see example.py and docs/NEW_PROJECT.md).

`routers` is included by app/main.py; add your own routers to this list.
"""

from app.domain import example

routers = [example.router]
