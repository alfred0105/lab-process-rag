from app.main import app


def test_gemma_routes_keep_their_existing_api_contracts():
    # assistant_routes 분리 뒤에도 기존 URL과 HTTP 메서드를 유지합니다.
    paths = app.openapi()["paths"]

    assert "get" in paths["/api/ai/status"]
    assert "post" in paths["/api/assistant/ask"]
    assert "get" in paths["/api/assistant/history"]
    assert "post" in paths["/api/simulations/input-review"]
