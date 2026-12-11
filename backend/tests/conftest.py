import pytest


@pytest.fixture(autouse=True)
def disable_live_ai_provider(monkeypatch):
    # 일반 회귀 실행에서 사용자 .env의 모델을 메모리에 올리지 않는다.
    # AI 계약 테스트는 필요한 설정과 응답을 각 테스트 안에서 지정한다.
    monkeypatch.setenv("AI_PROVIDER", "disabled")
