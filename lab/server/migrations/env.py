from alembic import context

from aerotrace_lab import models  # noqa: F401
from aerotrace_lab.db import Base, get_engine

with get_engine().connect() as connection:
    context.configure(
        connection=connection,
        target_metadata=Base.metadata,
        render_as_batch=True,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()
