import os

from psycopg.conninfo import make_conninfo


def checkpoint_dsn() -> str:
    override = os.getenv("AGENT_CHECKPOINT_DSN")
    if override:
        return override
    password = os.getenv("AGENT_DB_PASSWORD")
    if not password:
        return ""
    return make_conninfo(
        host="postgres", port=5432, dbname="agent", user="agent_state",
        password=password, connect_timeout=5,
    )
