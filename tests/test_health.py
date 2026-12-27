"""Smoke test: the application starts and answers."""

import re

from fastapi.testclient import TestClient


def test_health(client: TestClient) -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_static_files_have_versioned_addresses(client: TestClient) -> None:
    page = client.get("/setup").text

    urls = re.findall(r'"(/static/[^"]+)"', page)

    assert len(urls) == 2
    assert all(re.search(r"\?v=[0-9a-f]{12}$", url) for url in urls)
    assert all(client.get(url).status_code == 200 for url in urls)
