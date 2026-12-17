from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path
import asyncio,sys,os,json,re,hashlib,subprocess,io
import read4,write4,a2a
from read4 import client,host,agent
from a2a import env
def now():
    return datetime.now(ZoneInfo("Asia/Ho_Chi_Minh")).isoformat(timespec="seconds")
def run():
    print("CP4 | Gateway, phân quyền và Research Agent | Minh (vminh21)")
    print("Bắt đầu",now())
    print("Commit",subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip())
    print("Docker Compose riêng, AGENT_LOCAL_DEMO=0. Agent API, LiteLLM v1.111.0, ba MCP, Research Agent, PostgreSQL 16 và Qdrant v1.20.3.")
    print("Ollama cục bộ qua LiteLLM: llm = qwen3:1.7b, embed = embeddinggemma:latest (384 chiều).")
    print("Dữ liệu của nhóm: generator.load --seed 28, data/sql, documents.json qua Bronze, Silver, contract và embed.")
    print("Phạm vi CP4. Không chạy CDC, Gold, Airflow hay Langfuse. Không dùng phản hồi mô phỏng.")
    print("HTTP qua 127.0.0.1. Log không chứa mật khẩu, JWT, chữ ký duyệt hoặc khóa truy cập.")
    counts=write4.compose("exec","-T","postgres","psql","-XAt","-U","postgres","-d","capstone","-c","SELECT (SELECT count(*) FROM crm.accounts), (SELECT count(*) FROM erp.orders), (SELECT count(*) FROM erp.credit_requests)").strip()
    print("\nSQL | crm.accounts, erp.orders, erp.credit_requests =",counts)
    r=client.get(host+"28107/collections/docs",headers={"api-key":env["QDRANT_API_KEY"]})
    data=r.json()["result"]
    print(f'GET :28107/collections/docs  HTTP {r.status_code}  points={data["points_count"]}  dim={data["config"]["params"]["vectors"]["size"]}')
    assert r.status_code==200 and data["points_count"]==45 and data["config"]["params"]["vectors"]["size"]==384
    headers=read4.login()
    asyncio.run(read4.listing(headers))
    print()
    baseline=write4.snapshot('Trước thử quyền')
    read4.reads(headers,write4.intent.account_id,write4.args)
    result=write4.check(headers,baseline)
    print("\n4. ",end="")
    a2a.check()
    assert result==write4.snapshot("Sau A2A")
    print("\nĐối chiếu qua backend POST /tools/call với ask_research_agent")
    for role in read4.roles:
        r=client.post(agent+"/tools/call",headers=headers[role],json={"tool":"ask_research_agent","args":{"question":"Trần hạn mức tín dụng theo phân khúc SME, mid và enterprise là bao nhiêu? Trả lời một câu và trích mã tài liệu nguồn dạng [DOC-...]."}})
        print(f"  {role:<8} HTTP {r.status_code}",end=" ")
        if role=='viewer':
            print(r.json().get('detail'))
            assert r.status_code==403
        else:
            print(r.json().get('result',{}).get('sources'))
            assert r.status_code==200 and 'DOC-CREDIT-02' in r.json()['result']['sources']
    r=client.get(host+"28111/metrics",headers={"Authorization":"Bearer "+env['A2A_TOKEN']})
    print(f"  GET :28111/metrics  HTTP {r.status_code}")
    for l in r.text.splitlines():
        if l.startswith("day28_a2a_tasks_total{"): print("  "+l)
    assert r.status_code==200 and result==write4.snapshot("Sau gọi qua backend")
    print("\nKết thúc",now())
    print("Kết quả: 8/8 công cụ qua gateway. Viewer bị từ chối đọc ERP ở cả hai lớp.")
    print("Hai lần duyệt cùng khóa chỉ thêm 1 dòng submitted. A2A yêu cầu token, trả nguồn đã kiểm và không thay đổi ERP.")
if __name__=="__main__":
    assert __debug__ and os.environ['COMPOSE_PROJECT_NAME'].startswith("cp4-minh-")
    run()
