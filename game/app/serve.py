"""Run the game server: ``python -m app.serve`` (the image's command).

Uvicorn on its own answers SIGTERM by closing every WebSocket with 1012
before the app hears about it, which would leave games without a
``game_end``. This server first ends every game still in progress as
``abandoned`` at its next tick boundary and closes it with 1001 (SRS
Appendix E, "Shutdown"), then lets uvicorn finish.

In Kubernetes this is the last step: the pod's ``preStop`` hook has already
drained the server and waited for games in progress to end (FR-D-18), so
normally no game is left by the time SIGTERM arrives.
"""

from __future__ import annotations

import os

import uvicorn

from app.main import app


class GameServer(uvicorn.Server):
    """Uvicorn, but games in progress end as ``abandoned`` (close 1001) before
    uvicorn closes the connections."""

    async def shutdown(self, sockets=None) -> None:
        await self.config.app.state.server.registry.abandon_all()
        await super().shutdown(sockets=sockets)


def main() -> None:
    config = uvicorn.Config(
        app,
        host=os.environ.get("HOST", "0.0.0.0"),
        port=int(os.environ.get("PORT", "8000")),
        # The structured http_request events replace uvicorn's plain-text access log.
        access_log=False,
        # Never take the client address from X-Forwarded-For: /internal/* trusts loopback only.
        proxy_headers=False,
        timeout_graceful_shutdown=5,
    )
    GameServer(config).run()


if __name__ == "__main__":
    main()
