from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from alembic import command
from alembic.runtime.migration import MigrationContext
from fastapi.testclient import TestClient
from sqlmodel import Session, create_engine

from app.main import create_app
from app.schemas.Repository import Repository
from app.schemas.index_records import IndexedChunk, RepositoryIndex
from database_fixture import migration_config, upgrade_database


class DatabaseMigrationTest(TestCase):
    def test_health_requires_a_migrated_database(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        database_url = f"sqlite:///{(root / 'index.db').as_posix()}"

        with TestClient(create_app(database_url)) as client:
            self.assertEqual(client.get("/healthz").status_code, 503)
            upgrade_database(database_url)
            response = client.get("/healthz")
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json(), {"status": "ok"})

    def test_upgrade_adopts_the_existing_schema_and_preserves_indexed_chunks(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        database_url = f"sqlite:///{(root / 'legacy.db').as_posix()}"
        engine = create_engine(database_url)
        self.addCleanup(engine.dispose)
        Repository.metadata.create_all(engine)
        commit_hash = "7" * 40
        embedding = b"\x00\x00\x80\x3f"
        with Session(engine) as session:
            session.add(Repository(id="legacy", url="https://example.invalid/legacy"))
            session.flush()
            session.add(RepositoryIndex(
                repository_id="legacy", version=1, head_sha=commit_hash,
                commits_indexed=1, chunk_count=1, vector_dimension=1,
            ))
            session.flush()
            session.add(IndexedChunk(
                repository_id="legacy", commit_hash=commit_hash, position=0,
                payload={"file_path": "example.py", "content": "+example()"}, embedding=embedding,
            ))
            session.commit()

        upgrade_database(database_url)
        upgrade_database(database_url)
        command.check(migration_config(database_url))

        with engine.connect() as connection:
            self.assertEqual(MigrationContext.configure(connection).get_current_revision(), "0001_repository_index")
        with Session(engine) as session:
            self.assertEqual(session.get(RepositoryIndex, "legacy").head_sha, commit_hash)
            chunk = session.get(IndexedChunk, ("legacy", commit_hash, 0))
            self.assertEqual(chunk.payload["content"], "+example()")
            self.assertEqual(chunk.embedding, embedding)
