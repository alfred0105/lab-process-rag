from datetime import datetime, timezone

from app.db.time import utc_now_naive


def test_database_timestamp_is_naive_utc_for_existing_datetime_columns():
    before = datetime.now(timezone.utc).replace(tzinfo=None)

    value = utc_now_naive()

    after = datetime.now(timezone.utc).replace(tzinfo=None)
    assert value.tzinfo is None
    assert before <= value <= after
