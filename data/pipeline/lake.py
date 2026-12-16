"""Đọc/ghi Delta và JSON trong lake. LAKE_URI là s3://lake (MinIO) hoặc thư mục cục bộ khi test."""
import json
import os

import duckdb
from deltalake import DeltaTable, write_deltalake
from deltalake.exceptions import TableNotFoundError
from pyarrow import fs


class StepError(Exception):
    """Bước không hoàn thành được. 422 là vi phạm contract (không retry), 409/5xx là trạng thái khác."""

    def __init__(self, status, message, **detail):
        super().__init__(message)
        self.status = status
        self.detail = {"message": message, **detail}


class Lake:
    def __init__(self, uri):
        self.uri = uri.rstrip("/")
        self.options = {}
        if self.uri.startswith("s3://"):
            endpoint = os.environ["S3_ENDPOINT"]
            key, secret = os.environ["S3_ACCESS_KEY"], os.environ["S3_SECRET_KEY"]
            self.options = {"AWS_ENDPOINT_URL": endpoint, "AWS_ACCESS_KEY_ID": key,
                            "AWS_SECRET_ACCESS_KEY": secret, "AWS_REGION": "us-east-1",
                            "AWS_ALLOW_HTTP": "true"}
            base = fs.S3FileSystem(endpoint_override=endpoint, access_key=key, secret_key=secret,
                                   region="us-east-1", allow_bucket_creation=True)
            root = self.uri.removeprefix("s3://")
        else:
            base, root = fs.LocalFileSystem(), self.uri
        base.create_dir(root)
        self.fs = fs.SubTreeFileSystem(root, base)

    # --- Delta ---
    def table(self, name, version=None):
        try:
            return DeltaTable(f"{self.uri}/{name}", version=version, storage_options=self.options)
        except TableNotFoundError:
            return None

    def read(self, name, version=None):
        table = self.table(name, version)
        return None if table is None else table.to_pyarrow_table()

    def append(self, name, data):
        write_deltalake(f"{self.uri}/{name}", data, mode="append", storage_options=self.options)

    def overwrite(self, name, data, key):
        """Ghi đè và trả version. Nội dung không đổi thì giữ nguyên version (replay an toàn)."""
        data = data.sort_by(key)
        old = self.table(name)
        if old is not None:
            current = old.to_pyarrow_table()
            if current.column_names == data.column_names and \
                    current.cast(data.schema).sort_by(key).equals(data):
                return old.version()
        write_deltalake(f"{self.uri}/{name}", data, mode="overwrite", schema_mode="overwrite",
                        storage_options=self.options)
        return self.table(name).version()

    # --- JSON ---
    def get_json(self, path, default=None):
        try:
            with self.fs.open_input_stream(path) as stream:
                return json.loads(stream.read())
        except FileNotFoundError:
            return default

    def put_json(self, path, value):
        if not self.options:
            self.fs.create_dir(path.rpartition("/")[0])
        with self.fs.open_output_stream(path) as stream:
            stream.write(json.dumps(value, ensure_ascii=False, indent=2).encode("utf-8"))

    def list(self, path, kind=fs.FileType.File):
        infos = self.fs.get_file_info(fs.FileSelector(path, allow_not_found=True))
        return sorted((i.path for i in infos if i.type == kind), reverse=True)


def query(sql, **views):
    """Chạy một câu DuckDB trên các bảng Arrow, trả bảng Arrow."""
    with duckdb.connect() as con:
        con.execute("SET TimeZone = 'UTC'")
        for name, data in views.items():
            con.register(name, data)
        return con.sql(sql).to_arrow_table()
