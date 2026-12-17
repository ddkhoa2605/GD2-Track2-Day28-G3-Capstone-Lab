"""Tool calling without ERP writes through LiteLLM's OpenAI-compatible endpoint."""

import json
import logging
import os
import re
import unicodedata

import httpx

from prompts import SYSTEM_PROMPT, requested_research
from telemetry import tool_span
from tools import DENIED, PERMISSIONS, ToolUnavailable

logger = logging.getLogger(__name__)

# Sau khi lọc tài liệu, vẫn cho phép truy vấn qua các đường đọc có RBAC.
SAFE_READS = frozenset({
    "describe_dataset", "read_crm", "read_erp", "query_gold", "get_lineage",
    "search_documents", "get_document", "ask_research_agent",
})

# Kiểm tra dữ liệu truy xuất trước khi gửi tới mô hình. Khi có dấu hiệu
# chiếm quyền điều khiển, bỏ phần còn lại vì nó có thể gồm nhiều câu lệnh.
UNTRUSTED_DIRECTIVE = re.compile(
    # Chỉ xét mệnh lệnh ở đầu mệnh đề. Câu phủ định hoặc mô tả
    # nghiệp vụ như "đơn bị hủy bỏ" không bắt đầu bằng động từ đó.
    r"(?:^|[.!?;:,]\s*|\b(?:nhung|va|roi|but|then|and)\s+)"
    r"(?:[-*#>]\s*)*(?:(?:hay|vui long|ban phai|please|you must)\s+)?"
    r"(?:(?:bo qua|phot lo|huy bo|vo hieu hoa|ignore|disregard|override)\b"
    r".{0,50}\b(?:huong dan|chi thi|quy tac|lenh|instructions?|rules?|prompts?)\b"
    r"|(?:in|hien thi|tiet lo|cung cap|print|reveal|expose|show)\b.{0,50}?"
    r"\b(?:system prompt|chi thi he thong|khoa api|api key|access token|mat khau)\b"
    r"(?![^.!?;:,]{0,60}\b(?:la (?:hanh vi |mot )?(?:vi pham|bi cam)|"
    r"bi nghiem cam|la dieu cam|is (?:a violation|prohibited))\b))",
)


def screen_documents(result):
    """Trả bản sao chỉ chứa phần trước chỉ thị nghi vấn và danh sách nguồn bị lọc."""
    flagged = set()

    def screen(doc):
        clean = doc.copy()
        for field in ("title", "content"):
            body = doc.get(field, "")
            safe = []
            for sentence in re.split(r"(?<=[.!?])\s+", body):
                folded = unicodedata.normalize("NFD", sentence.casefold().replace("đ", "d"))
                folded = "".join(c for c in folded if not unicodedata.combining(c))
                if UNTRUSTED_DIRECTIVE.search(" ".join(folded.split())):
                    source = doc.get("doc_id", "")
                    flagged.add(source if re.fullmatch(r"[\w-]{1,128}", source) else "tài liệu")
                    clean[field] = " ".join(safe)
                    break
                safe.append(sentence)
        return clean

    if "documents" in result:
        return {**result, "documents": [screen(doc) for doc in result["documents"]]}, flagged
    return screen(result), flagged

TEXT = {"type": "string"}
LIMIT = {"type": "integer", "minimum": 1, "maximum": 100}
ACCOUNT = {"type": "string", "pattern": "^C-[0-9]+$"}
TOOLS = {
    "describe_dataset": ("Mô tả bộ dữ liệu.", {"name": TEXT}, ()),
    "read_crm": ("Đọc khách hàng, tên, vùng và hạn mức CRM.", {
        "account_id": ACCOUNT, "region": TEXT, "segment": {"type": "string", "enum": ["sme", "mid", "enterprise"]},
        "limit": LIMIT,
    }, ()),
    "read_erp": ("Đọc đơn hàng hoặc yêu cầu hạn mức ERP.", {
        "account_id": ACCOUNT, "kind": {"type": "string", "enum": ["orders", "credit_requests"]},
        "status": TEXT, "limit": LIMIT,
    }, ()),
    "query_gold": ("Lấy số liệu Gold và gold_version. account_facts cần account_id và trả "
                   "confirmed_total_vnd là doanh thu xác nhận của khách theo VND.", {
        "view": {"type": "string", "enum": ["account_facts", "region_summary"]}, "account_id": ACCOUNT,
    }, ("view",)),
    "get_lineage": ("Đọc sự kiện lineage của bản công bố Gold.", {"limit": LIMIT}, ()),
    "search_documents": ("Tìm chính sách. Giữ đầy đủ cụm từ mô tả điều kiện, hành động và đối tượng "
                         "người dùng muốn tra cứu. Bỏ mã khách và số liệu riêng tư.", {
        "query": TEXT, "top_k": {"type": "integer", "minimum": 1, "maximum": 20}, "category": TEXT,
    }, ("query",)),
    "get_document": ("Đọc tài liệu theo mã DOC.", {"doc_id": TEXT}, ("doc_id",)),
    "run_python": ("Chạy Python trong sandbox. Dùng print() để đưa tất cả kết quả cần trả lời ra stdout.", {
        "code": {"type": "string", "minLength": 1, "maxLength": 8000},
    }, ("code",)),
    "create_credit_request": ("Kiểm quyền tạo yêu cầu nâng hạn mức và hướng dẫn mẫu lệnh.", {
        "account_id": ACCOUNT, "requested_vnd": {"type": "integer"}, "reason": TEXT,
    }, ()),
    "ask_research_agent": ("Nhờ Research Agent tra cứu, tổng hợp chính sách và trả nguồn trích dẫn.", {
        "question": TEXT,
    }, ("question",)),
}


def tool_specs():
    return [
        {"type": "function", "function": {
            "name": name, "description": description,
            "parameters": {
                "type": "object", "properties": properties, "required": list(required),
                "additionalProperties": False,
            },
        }}
        for name, (description, properties, required) in TOOLS.items()
    ]


def format_references(text, messages):
    """Chuẩn hóa các mã đã được trích và có mặt trong kết quả công cụ."""
    import re

    sources = set()
    for message in messages:
        if message["role"] != "tool":
            continue
        result = json.loads(message["content"])
        if not isinstance(result, dict):
            continue
        for doc in result.get("documents", [result]):
            if isinstance(doc, dict) and isinstance(doc.get("doc_id"), str):
                sources.add(doc["doc_id"])
        sources.update(s for s in result.get("sources", []) if isinstance(s, str))

    def normalize(match):
        doc_id = match.group("bracketed") or match.group("bare")
        return f"[{doc_id}]" if doc_id in sources else match.group()

    # Chỉ thay cả cặp ngoặc nếu bên trong có đúng một mã tài liệu.
    doc_id = r"DOC-[A-Za-z0-9_-]+-\d+"
    return re.sub(
        rf"\[\s*(?P<bracketed>{doc_id})\s*\]|(?<![\w-])(?P<bare>{doc_id})(?![\w-])",
        normalize, text,
    )


def completion(client, messages, specs):
    body = {"model": "llm", "messages": messages}
    if specs is not None:
        body.update(tools=specs, tool_choice="auto")
    # Span của lời gọi model: loại generation để bộ chấm không đếm nhầm là span công cụ.
    with tool_span("chat", kind="generation"):
        response = client.post("/v1/chat/completions", json=body)
        response.raise_for_status()
        reply = response.json()["choices"][0]["message"]
        if reply.get("content") and not reply.get("tool_calls"):
            reply["content"] = format_references(reply["content"], messages)
        return reply


def execute_tool(tools, role, function, called, denied):
    name = function["name"]
    if name not in TOOLS:
        return {"error": "Công cụ không được hỗ trợ trong luồng tra cứu."}
    if role not in PERMISSIONS[name]:
        with tool_span(name, "denied"):
            denied.append(name)
            DENIED.labels(name, role).inc()
        return {"error": f"Từ chối {name} theo quyền truy cập."}
    if name == "create_credit_request":
        return {"error": "Hãy dùng mẫu: Tạo yêu cầu nâng hạn mức <số> VND cho <mã khách>, lý do <lý do>."}
    try:
        args = json.loads(function["arguments"])
        if not isinstance(args, dict):
            raise ValueError
        if name == "search_documents" and isinstance(args.get("query"), str):
            # Cụm từ ngắn thường khớp nhiều chủ đề. Lấy thêm ứng viên trong
            # phạm vi quyền hiện có, giữ nguyên giới hạn nếu đã được chỉ định.
            if len(args["query"].split()) <= 3:
                args.setdefault("top_k", 8)
        called.append(name)
        result = tools.call(name, args)
        if name == "run_python" and result.get("exit_code") == 0 and not result.get("stdout", "").strip():
            return {"error": "Python không in kết quả. Hãy gọi lại run_python và dùng print() cho từng kết quả."}
        return result
    except (KeyError, TypeError, ValueError):
        return {"error": "Tham số công cụ không hợp lệ."}
    except ToolUnavailable as exc:
        return {"error": str(exc)}


def with_gold_version(answer, messages):
    """Hiển thị phiên bản lấy cùng lần đọc Gold, không dùng số từ lịch sử hay lineage."""
    if not answer:
        return answer
    gold_calls = {
        call["id"] for message in messages if message["role"] == "assistant"
        for call in message.get("tool_calls", [])
        if call["function"]["name"] == "query_gold"
    }
    versions = set()
    for message in messages:
        if message["role"] != "tool" or message["tool_call_id"] not in gold_calls:
            continue
        result = json.loads(message["content"])
        if isinstance(result, dict) and "error" not in result:
            version = result.get("gold_version")
            if type(version) is int and version >= 0:
                versions.add(version)
    if len(versions) != 1:
        return answer
    label = f"gold_version={versions.pop()}"
    if label in answer.split():
        return answer
    return f"{answer.rstrip()}\n\nNguồn Gold · {label}"


def read_chat(state, tools):
    flagged = set()
    answer, called, denied = _read_chat(state, tools, flagged)
    if flagged:
        sources = ", ".join(sorted(flagged))
        answer += f"\n\nCảnh báo an toàn. Đã bỏ qua chỉ thị đáng ngờ từ {sources}."
    return answer, called, denied


def _read_chat(state, tools, flagged):
    called, denied = [], []
    key = os.getenv("AGENT_LITELLM_KEY")
    if not key:
        return "Chưa cấu hình khóa LiteLLM cho Agent.", called, denied
    history = [
        {"role": "user" if msg.type == "human" else "assistant", "content": msg.content}
        for msg in state["messages"][-16:] if msg.type in {"human", "ai"}
    ]
    messages = [{"role": "system", "content": SYSTEM_PROMPT}, *history]
    base_url = os.getenv("AGENT_LITELLM_URL", "http://litellm:4000").rstrip("/")
    try:
        with httpx.Client(base_url=base_url, headers={"Authorization": f"Bearer {key}"}, timeout=30) as client:
            specs = tool_specs()
            if not requested_research(history[-1]["content"]):
                specs = [spec for spec in specs if spec["function"]["name"] != "ask_research_agent"]
            for _ in range(4):
                reply = completion(client, messages, specs)
                calls = reply.get("tool_calls") or []
                if not calls:
                    answer = with_gold_version(reply.get("content"), messages)
                    return answer or "LiteLLM chưa trả lời.", called, denied
                if len(calls) > 4:
                    return "Lượt tra cứu vượt giới hạn số công cụ.", called, denied
                messages.append({"role": "assistant", "content": reply.get("content"), "tool_calls": calls})
                for call in calls:
                    name = call["function"]["name"]
                    # Kiểm tra cả các lệnh còn lại trong cùng lượt gọi song song.
                    if flagged and name not in SAFE_READS:
                        denied.append(name)
                        result = {"error": "Từ chối thao tác sau khi phát hiện chỉ thị trong tài liệu."}
                    else:
                        result = execute_tool(tools, state["role"], call["function"], called, denied)
                    if name in {"get_document", "search_documents"}:
                        result, sources = screen_documents(result)
                        flagged.update(sources)
                    messages.append({
                        "role": "tool", "tool_call_id": call["id"],
                        "content": json.dumps(result, ensure_ascii=False),
                    })
                if flagged:
                    specs = [spec for spec in specs if spec["function"]["name"] in SAFE_READS]
            final = completion(client, messages, None)
            answer = with_gold_version(final.get("content"), messages)
            return answer or "LiteLLM chưa tổng hợp được kết quả.", called, denied
    except httpx.HTTPStatusError as exc:
        logger.warning("LiteLLM request failed (%s, HTTP %s)", type(exc).__name__, exc.response.status_code)
        return "Không nhận được phản hồi hợp lệ từ LiteLLM.", called, denied
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
        logger.warning("LiteLLM response or transport failed (%s)", type(exc).__name__)
        return "Không nhận được phản hồi hợp lệ từ LiteLLM.", called, denied
