import os,sys, httpx
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0,"data")
env=dict(s.split("=",1) for s in Path(".env").read_text().splitlines() if s and not s.startswith("#") and "=" in s)
os.environ.update(DOCUMENTS_PATH="data/generator/documents.json",LITELLM_URL="http://127.0.0.1:28108",QDRANT_URL="http://127.0.0.1:28107",LITELLM_KEY=env['LITELLM_KEY_PIPELINE'],QDRANT_API_KEY=env["QDRANT_API_KEY"])
from pipeline import documents, metrics
from pipeline.lake import Lake
lake=Lake(str(Path("lake").resolve()))
for f in [documents.bronze, documents.silver, documents.check, documents.embed]:
    print(f.__name__,f(lake,SimpleNamespace(outputs={}),metrics),flush=True)
