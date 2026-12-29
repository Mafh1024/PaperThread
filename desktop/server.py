"""Bind an available loopback port before notifying Electron."""
import socket
import sys

import uvicorn
from fastapi.staticfiles import StaticFiles

from backend.api import app

if getattr(sys, "frozen", False):
    app.mount("/", StaticFiles(directory=sys.argv[2], html=True))

with socket.socket() as listener:
    if sys.platform != "win32":
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", int(sys.argv[1])))
    print(listener.getsockname()[1], flush=True)
    config = uvicorn.Config(app, loop="asyncio", http="h11", ws="none")
    uvicorn.Server(config).run(sockets=[listener])
