import os

from psycopg import AsyncConnection
from psycopg.rows import dict_row

from .web import required


async def connect(*, read_only=True):
    return await AsyncConnection.connect(
        host=os.getenv("PGHOST", "postgres"),
        port=int(os.getenv("PGPORT", "5432")),
        user="agent_app",
        dbname="capstone",
        password=required("APP_DB_PASSWORD"),
        row_factory=dict_row,
        connect_timeout=5,
        options="-c statement_timeout=10000"
        + (" -c default_transaction_read_only=on" if read_only else ""),
    )
