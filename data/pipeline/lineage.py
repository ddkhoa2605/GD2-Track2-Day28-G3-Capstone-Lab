"""OpenLineage RunEvent START/COMPLETE/FAIL cho mỗi bước, lưu ở lineage/YYYYMMDD/*.json."""
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone

from pyarrow.fs import FileType

PRODUCER = "https://github.com/OpenLineage/OpenLineage/tree/1.40.0/client/python"
SPEC = "https://openlineage.io/spec/2-0-2/OpenLineage.json#/$defs/RunEvent"
FACETS = "https://openlineage.io/spec/facets"

SILVER = ["silver/accounts", "silver/orders", "silver/credit_requests"]
INPUTS = {
    "bronze": ["kafka/vin.crm.accounts", "kafka/vin.erp.orders", "kafka/vin.erp.credit_requests"],
    "silver": ["bronze/cdc"], "contract": SILVER, "gold": SILVER,
    "publish": ["gold/account_facts", "gold/region_summary"],
    "docs_bronze": ["files/documents.json"], "docs_silver": ["bronze/documents"],
    "docs_contract": ["silver/documents"], "docs_embed": ["silver/documents"],
}


def facet(schema, **values):
    return {"_producer": PRODUCER, "_schemaURL": schema, **values}


class Run:
    def __init__(self, lake, step, airflow_run_id):
        self.lake, self.step, self.airflow_run_id = lake, step, airflow_run_id
        self.run_id = str(uuid.uuid4())
        self.outputs = {}      # tên dataset -> {"rows": n, "version": v}
        self.discard = False   # lượt bronze không có gì mới: bỏ qua để không chìm lineage thật

    def emit(self, kind, at=None, error=None, outputs=()):
        at = at or datetime.now(timezone.utc)
        facets = {"airflow": facet(SPEC, dag_run_id=self.airflow_run_id)}
        if error:
            facets["errorMessage"] = facet(f"{FACETS}/1-0-1/ErrorMessageRunFacet.json",
                                           message=error, programmingLanguage="python")
        event = {
            "eventType": kind, "eventTime": at.isoformat(), "producer": PRODUCER, "schemaURL": SPEC,
            "run": {"runId": self.run_id, "facets": facets},
            "job": {"namespace": "vin-day28", "name": f"pipeline.{self.step}"},
            "inputs": [{"namespace": "vin-day28", "name": name} for name in INPUTS[self.step]],
            "outputs": [{
                "namespace": "vin-day28", "name": name,
                "facets": {} if out.get("version") is None else {
                    "version": facet(f"{FACETS}/1-0-1/DatasetVersionDatasetFacet.json",
                                     datasetVersion=str(out["version"]))},
                "outputFacets": {"outputStatistics": facet(
                    f"{FACETS}/1-0-2/OutputStatisticsOutputDatasetFacet.json", rowCount=out["rows"])},
            } for name, out in dict(outputs).items()],
        }
        self.lake.put_json(f"lineage/{at:%Y%m%d}/{at:%H%M%S%f}-{self.step}-{kind}.json", event)


@contextmanager
def track(lake, step, airflow_run_id):
    run = Run(lake, step, airflow_run_id)
    started_at = datetime.now(timezone.utc)
    quiet = step.endswith("bronze")  # chờ biết có dữ liệu mới rồi mới ghi START
    if not quiet:
        run.emit("START", started_at)
    try:
        yield run
    except Exception as error:
        if quiet:
            run.emit("START", started_at)
        run.emit("FAIL", error=str(error) or type(error).__name__)
        raise
    if run.discard:
        return
    if quiet:
        run.emit("START", started_at)
    run.emit("COMPLETE", outputs=run.outputs)


def recent(lake, limit):
    paths = []
    for day in lake.list("lineage", FileType.Directory):
        paths += lake.list(day)
        if len(paths) >= limit:
            break
    return [lake.get_json(path) for path in paths[:limit]]
