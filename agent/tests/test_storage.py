"""Repository, blob store, database engine and the T-SQL script runner."""

import re
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import Engine, create_engine, inspect, text

from doc_agent.config import Settings
from doc_agent.domain import Author, FileKind, NewVersion
from doc_agent.errors import NotFoundError, SchemaMissingError
from doc_agent.storage.blob_store import SqlBlobStore
from doc_agent.storage.models import Base
from doc_agent.storage.repository import Repository, connect, create_db_engine, missing_tables
from doc_agent.storage.schema import apply_script, main, split_batches
from tests.conftest import DATABASE_SCRIPTS, TEST_DATABASE_PASSWORD, TEST_DATABASE_URL

TABLES = sorted(
    ["chat_sessions", "files", "file_versions", "file_blobs", "checkpoints", "checkpoint_writes"]
)


def _new_version(key: str = "a" * 32, note: str | None = None) -> NewVersion:
    return NewVersion(
        blob_key=key,
        mime="image/png",
        extension="png",
        size_bytes=3,
        sha256="0" * 64,
        page_count=None,
        created_by=Author.USER,
        note=note,
    )


@pytest.fixture
def engine(settings: Settings) -> Iterator[Engine]:
    db = create_db_engine(settings.database_url, settings.database_password.get_secret_value())
    yield db
    db.dispose()


@pytest.fixture
def repo(engine: Engine) -> Repository:
    return Repository(engine)


@pytest.fixture
def blobs(engine: Engine) -> SqlBlobStore:
    return SqlBlobStore(engine)


class TestSqlBlobStore:
    def test_round_trip_and_delete(self, blobs: SqlBlobStore) -> None:
        data = bytes(range(256)) * 400  # ~100 KB of binary, larger than one database page

        key = blobs.put(data)

        assert blobs.get(key) == data
        blobs.delete(key)
        with pytest.raises(NotFoundError):
            blobs.get(key)

    def test_keys_are_unique(self, blobs: SqlBlobStore) -> None:
        assert blobs.put(b"a") != blobs.put(b"a")

    def test_delete_missing_key_is_a_no_op(self, blobs: SqlBlobStore) -> None:
        blobs.delete("f" * 32)

    @pytest.mark.parametrize("key", ["../../etc/passwd", "ABC", "a" * 31, "g" * 32])
    def test_rejects_malformed_keys(self, blobs: SqlBlobStore, key: str) -> None:
        with pytest.raises(ValueError, match="invalid blob key"):
            blobs.get(key)
        with pytest.raises(ValueError, match="invalid blob key"):
            blobs.delete(key)


class TestRepository:
    def test_add_file_creates_version_one(self, repo: Repository) -> None:
        session = repo.create_session()

        stored = repo.add_file(session.id, "cat.png", FileKind.IMAGE, _new_version())

        assert stored.kind is FileKind.IMAGE
        assert [v.version for v in stored.versions] == [1]
        assert stored.created_at.tzinfo is not None

    def test_add_version_increments(self, repo: Repository) -> None:
        session = repo.create_session()
        stored = repo.add_file(session.id, "cat.png", FileKind.IMAGE, _new_version())

        second = repo.add_version(stored.id, _new_version("b" * 32, note="made it blue"))

        assert second.version == 2
        reloaded = repo.get_file(stored.id)
        assert reloaded.latest.note == "made it blue"
        assert reloaded.version_named(1) is not None
        assert reloaded.version_named(3) is None

    def test_list_files_is_scoped_to_session(self, repo: Repository) -> None:
        first, second = repo.create_session(), repo.create_session()
        repo.add_file(first.id, "a.png", FileKind.IMAGE, _new_version())

        assert len(repo.list_files(first.id)) == 1
        assert repo.list_files(second.id) == []

    def test_delete_returns_all_blob_keys(self, repo: Repository) -> None:
        session = repo.create_session()
        stored = repo.add_file(session.id, "a.png", FileKind.IMAGE, _new_version("a" * 32))
        repo.add_version(stored.id, _new_version("b" * 32))

        keys = repo.delete_file(stored.id)

        assert sorted(keys) == ["a" * 32, "b" * 32]
        with pytest.raises(NotFoundError):
            repo.get_file(stored.id)

    def test_missing_ids_raise_not_found(self, repo: Repository) -> None:
        with pytest.raises(NotFoundError):
            repo.get_session("nope")
        with pytest.raises(NotFoundError):
            repo.add_file("nope", "a.png", FileKind.IMAGE, _new_version())
        with pytest.raises(NotFoundError):
            repo.add_version("nope", _new_version())
        with pytest.raises(NotFoundError):
            repo.delete_file("nope")


class TestEngine:
    def test_connect_overrides_password_and_database(self) -> None:
        engine = connect(
            "mssql+mssqlpython://app:from-url@db.test:1433/doc_agent?Encrypt=yes",
            "from-secret",
            database="master",
        )

        assert engine.url.password == "from-secret"
        assert engine.url.database == "master"
        assert engine.url.query == {"Encrypt": "yes"}

    def test_connect_keeps_the_url_when_nothing_overrides_it(self) -> None:
        engine = connect("mssql+mssqlpython://app:from-url@db.test:1433/doc_agent")

        assert engine.url.password == "from-url"
        assert engine.url.database == "doc_agent"

    def test_missing_tables_lists_what_the_database_lacks(self, tmp_path: Path) -> None:
        engine = create_engine(f"sqlite:///{tmp_path / 'empty.db'}")

        assert missing_tables(engine) == TABLES
        Base.metadata.create_all(engine)
        assert missing_tables(engine) == []

    def test_sqlite_file_gets_its_folder_and_tables(self, tmp_path: Path) -> None:
        database = tmp_path / "not" / "there" / "agent.db"

        engine = create_db_engine(f"sqlite:///{database}")

        assert database.is_file()
        assert sorted(inspect(engine).get_table_names()) == TABLES

    def test_sqlite_in_memory_needs_no_folder(self) -> None:
        engine = create_db_engine("sqlite://")

        assert sorted(inspect(engine).get_table_names()) == TABLES

    @pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs a SQL Server (TEST_DATABASE_URL)")
    def test_sql_server_without_the_schema_is_refused(self) -> None:
        # [master] exists on every server and never has the agent's tables.
        master = connect(TEST_DATABASE_URL, TEST_DATABASE_PASSWORD, database="master").url

        with pytest.raises(SchemaMissingError, match=r"chat_sessions.*001_create_schema\.sql"):
            create_db_engine(master.render_as_string(hide_password=False))

    @pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs a SQL Server (TEST_DATABASE_URL)")
    def test_sql_server_schema_script_can_run_again(self) -> None:
        engine = create_db_engine(TEST_DATABASE_URL, TEST_DATABASE_PASSWORD)
        assert apply_script(engine, DATABASE_SCRIPTS / "001_create_schema.sql") > 0
        assert missing_tables(engine) == []


class TestSchemaScript:
    """The SQL Server script is written by hand; it must match the SQLAlchemy models."""

    script = (DATABASE_SCRIPTS / "001_create_schema.sql").read_text(encoding="utf-8")

    @pytest.mark.parametrize("table", TABLES)
    def test_every_table_and_column_is_created(self, table: str) -> None:
        match = re.search(
            rf"CREATE TABLE \[dbo\]\.\[{table}\] \((.*?)\n    \);", self.script, re.DOTALL
        )
        assert match is not None, f"001_create_schema.sql does not create {table}"
        declared = set(re.findall(r"^\s+\[(\w+)\]", match.group(1), re.MULTILINE))
        assert declared == set(Base.metadata.tables[table].columns.keys())

    @pytest.mark.parametrize("table", TABLES)
    def test_every_table_is_granted_to_the_app_user(self, table: str) -> None:
        grants = (DATABASE_SCRIPTS / "002_grant_app_user.sql").read_text(encoding="utf-8")

        assert f"[dbo].[{table}]" in grants


class TestScriptRunner:
    def test_split_batches_separates_on_go_lines(self) -> None:
        script = "SELECT 1;\nGO\n\n  go  \nSELECT 2;\nSELECT 'GO home';\nGO;\n"

        assert split_batches(script) == ["SELECT 1;", "SELECT 2;\nSELECT 'GO home';"]

    def test_apply_script_runs_every_batch(self, tmp_path: Path) -> None:
        script = tmp_path / "script.sql"
        script.write_text(
            "CREATE TABLE notes (body TEXT);\nGO\nINSERT INTO notes VALUES ('a');\nGO\n",
            encoding="utf-8",
        )
        engine = create_engine(f"sqlite:///{tmp_path / 'scripted.db'}")

        assert apply_script(engine, script) == 2
        with engine.connect() as conn:
            assert conn.execute(text("SELECT body FROM notes")).scalar() == "a"

    def test_main_needs_a_database_url(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("DATABASE_URL", raising=False)

        assert main([str(tmp_path / "unused.sql")]) == 2

    def test_main_applies_scripts_to_the_configured_database(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        script = tmp_path / "script.sql"
        script.write_text("CREATE TABLE notes (body TEXT);\nGO\n", encoding="utf-8")
        database = tmp_path / "main.db"
        monkeypatch.setenv("DATABASE_URL", f"sqlite:///{database}")
        monkeypatch.delenv("DATABASE_PASSWORD", raising=False)

        assert main([str(script)]) == 0
        assert inspect(create_engine(f"sqlite:///{database}")).get_table_names() == ["notes"]
