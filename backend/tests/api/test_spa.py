import httpx
import pytest
import pytest_asyncio

from app import main


@pytest.fixture
def dist(tmp_path, monkeypatch):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<html>frontend</html>", encoding="utf-8")
    (dist / "assets").mkdir()
    (dist / "assets" / "app-abc.js").write_text("/* bundle */", encoding="utf-8")
    monkeypatch.setattr(main, "_frontend_dist", dist)
    return dist


@pytest_asyncio.fixture
async def spa_client(dist):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=main.app), base_url="http://test",
    ) as client:
        yield client


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/api", "/api/does-not-exist", "/audio", "/audio/missing.wav"])
async def test_get_spa_reserved_paths_return_json_404(spa_client, path):
    response = await spa_client.get(path)
    assert response.status_code == 404
    assert response.json() == {"detail": "Not Found"}


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/", "/index.html", "/reports/abc"])
async def test_get_spa_entry_point_is_not_cached(spa_client, path):
    response = await spa_client.get(path)
    assert response.status_code == 200
    assert response.text == "<html>frontend</html>"
    assert response.headers["cache-control"] == "no-cache"


@pytest.mark.asyncio
async def test_get_spa_assets_are_cached(spa_client):
    response = await spa_client.get("/assets/app-abc.js")
    assert response.status_code == 200
    assert response.text == "/* bundle */"
    assert response.headers["cache-control"] == "public, max-age=31536000, immutable"


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/..%2fprivate.txt", "/%2e%2e/private.txt", "/alias.txt"])
async def test_get_spa_only_serves_files_contained_in_dist(spa_client, dist, path):
    private = dist.parent / "private.txt"
    private.write_bytes(b"fixture outside the frontend")
    try:
        (dist / "alias.txt").symlink_to(private)
    except OSError:
        if path == "/alias.txt":
            pytest.skip("Symlink creation is unavailable")

    response = await spa_client.get(path)
    assert response.status_code in {200, 404}
    assert private.read_bytes() not in response.content
    if response.status_code == 200:
        assert response.text == "<html>frontend</html>"
