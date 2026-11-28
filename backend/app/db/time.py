from datetime import datetime, timezone


def utc_now_naive() -> datetime:
    """Return UTC as a naive datetime for the database's existing DateTime columns."""
    # 저장된 시각과 비교하는 기존 SQLite DateTime 값은 timezone 없는 UTC다.
    # 새 시각도 UTC에서 만든 뒤 tzinfo만 제거해 저장·비교 형식을 유지한다.
    return datetime.now(timezone.utc).replace(tzinfo=None)
