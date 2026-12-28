"""The development server, started by dev.ps1 with the port as the only argument."""

import logging
import sys

import uvicorn

ALL_INTERFACES = "0.0.0.0"  # so that a phone on the LAN can open the app


def show_localhost(record: logging.LogRecord) -> bool:
    """Log an address that a browser can open."""
    if isinstance(record.args, tuple):
        record.args = tuple("localhost" if a == ALL_INTERFACES else a for a in record.args)
    return True


if __name__ == "__main__":
    logging.getLogger("uvicorn.error").addFilter(show_localhost)
    uvicorn.run(
        "app.main:create_app",
        factory=True,
        reload=True,
        reload_dirs=["app"],
        host=ALL_INTERFACES,
        port=int(sys.argv[1]),
    )
