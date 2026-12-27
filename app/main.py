"""Web application entry point."""

from fastapi import FastAPI

app = FastAPI(title="BunkerManager")


@app.get("/health")
def health() -> dict[str, str]:
    """Report that the server is up."""
    return {"status": "ok"}
