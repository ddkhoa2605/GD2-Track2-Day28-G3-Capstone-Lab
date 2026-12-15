"""Metrics bắt buộc theo docs/API-SPEC.md."""
from prometheus_client import Counter, Gauge

STEPS = ("bronze", "silver", "contract", "gold", "publish",
         "docs_bronze", "docs_silver", "docs_contract", "docs_embed")
steps = Counter("day28_pipeline_steps_total", "Số lượt chạy từng bước", ["step", "outcome"])
contract_failure = Counter("day28_pipeline_contract_failures_total", "Vi phạm contract theo phép kiểm", ["check"])
gold_version = Gauge("day28_pipeline_gold_version", "Version Gold đã công bố")
published = Gauge("day28_pipeline_published_seconds", "Thời điểm công bố Gold gần nhất (Unix giây)")
cdc_delay = Gauge("day28_pipeline_cdc_delay_seconds", "Trễ từ sự kiện nguồn mới nhất tới lúc công bố")

# failed: contract từ chối dữ liệu. error: lỗi hạ tầng hoặc sai thứ tự bước.
for _step in STEPS:
    for _outcome in ("ok", "failed", "error"):
        steps.labels(_step, _outcome)
