from alembic import context

context.configure(connection=context.config.attributes["connection"], version_table_schema="kb")
with context.begin_transaction():
    context.run_migrations()
