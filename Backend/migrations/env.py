from alembic import context
from alembic.util import CommandError
from sqlalchemy import create_engine, pool, text

from app.schemas.index_records import IndexedChunk
from app.services.index_store import configured_database_url


def run_migrations() -> None:
    url = context.config.attributes.get("database_url") or configured_database_url()
    if url is None:
        raise CommandError("Set DATABASE_URL or the root .env PostgreSQL settings before running migrations")

    if context.is_offline_mode():
        context.configure(url=url, target_metadata=IndexedChunk.metadata, literal_binds=True)
        with context.begin_transaction():
            context.run_migrations()
        return

    engine = create_engine(url, poolclass=pool.NullPool, hide_parameters=True)
    try:
        with engine.connect() as connection:
            context.configure(connection=connection, target_metadata=IndexedChunk.metadata)
            with context.begin_transaction():
                if connection.dialect.name == "postgresql":
                    connection.execute(text("SELECT pg_advisory_xact_lock(71960427)"))
                context.run_migrations()
    finally:
        engine.dispose()


run_migrations()
