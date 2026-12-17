import subprocess,os
from pathlib import Path
env=dict(s.split("=",1) for s in Path(".env").read_text().splitlines() if s and not s.startswith("#") and "=" in s)
os.environ["PGPASSWORD"]=env["PG_ADMIN_PASSWORD"]
subprocess.run(["docker","compose","run","--rm","--no-deps","-T","-e","PGHOST=postgres","-e","PGUSER=postgres","-e","PGDATABASE=capstone","-e","PGPASSWORD","-v",f"{Path('data').resolve()}:/data:ro","-w","/data","--entrypoint","python","mcp-data","-m","generator.load","--seed","28"],check=True)
subprocess.run(["docker","compose","exec","-T","postgres","psql","-U","postgres","-d","capstone","-v","ON_ERROR_STOP=1"],input=Path("infra/postgres/grants.sql").read_bytes(),check=True)
