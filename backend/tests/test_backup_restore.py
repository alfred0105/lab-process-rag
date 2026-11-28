import sqlite3

from sqlalchemy import create_engine, text

from app import main


def test_schema_upgrade_backup_can_be_restored_without_losing_rows(
    tmp_path, monkeypatch
):
    # 운영 DB 경로 대신 임시 SQLite 파일만 열어 백업·복원 경계를 검증한다.
    source_path = tmp_path / "research.db"
    source_engine = create_engine(f"sqlite:///{source_path}")
    with source_engine.begin() as connection:
        connection.execute(
            text("CREATE TABLE research_parent (id INTEGER PRIMARY KEY)")
        )
        connection.execute(
            text(
                "CREATE TABLE research_data (id INTEGER PRIMARY KEY, parent_id INTEGER NOT NULL REFERENCES research_parent(id), value TEXT NOT NULL)"
            )
        )
        connection.execute(text("INSERT INTO research_parent (id) VALUES (7)"))
        connection.execute(
            text(
                "INSERT INTO research_data (id, parent_id, value) VALUES (1, 7, 'preserve-me')"
            )
        )

    class ConfigStub:
        def __init__(self, _path):
            self.values = {}

        def set_main_option(self, key, value):
            self.values[key] = value

    class ScriptStub:
        @staticmethod
        def from_config(_config):
            return ScriptStub()

        @staticmethod
        def get_current_head():
            return "test-head"

    monkeypatch.setattr(main, "DB_PATH", source_path)
    monkeypatch.setattr(main, "ROOT", tmp_path)
    monkeypatch.setattr(main, "engine", source_engine)
    monkeypatch.setattr(main, "Config", ConfigStub)
    monkeypatch.setattr(main, "ScriptDirectory", ScriptStub)

    backup_path = main.backup_before_schema_upgrade()
    assert backup_path is not None and backup_path.is_file()

    restored_path = tmp_path / "restored.db"
    restored_path.write_bytes(backup_path.read_bytes())
    with sqlite3.connect(restored_path) as restored:
        assert restored.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert restored.execute("PRAGMA foreign_key_check").fetchall() == []
        assert restored.execute(
            "SELECT id, parent_id, value FROM research_data"
        ).fetchall() == [(1, 7, "preserve-me")]
    source_engine.dispose()
