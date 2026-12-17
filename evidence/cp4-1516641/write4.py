import os,sys,subprocess,uuid,re,json,hashlib,time,datetime
from pathlib import Path
from read4 import client,agent,host,login
from a2a import env
sys.path.insert(0,"agent/api")
from approval import idempotency_key, CreditIntent
thread='cp4-'+uuid.uuid4().hex
intent=CreditIntent(account_id="C-1001",requested_vnd=2000000,reason="Bổ sung thiết bị văn phòng CP4")
key=idempotency_key("analyst:"+thread,intent)
args=intent.model_dump()|{"idempotency_key":key}
def compose(*args):
    assert os.environ["COMPOSE_PROJECT_NAME"].startswith("cp4-minh-")
    return subprocess.run(["docker","compose",*args],capture_output=True,text=True,check=True).stdout
def snapshot(note):
    assert re.fullmatch(r"[0-9a-f]{64}",key)
    sql=f"""SELECT json_build_object('total',count(*),'by_key',count(*) FILTER (WHERE idempotency_key='{key}'),
    'row', json_agg(json_build_array(id,status,account_id,requested_vnd,reason,updated_at)) FILTER (WHERE idempotency_key='{key}')) FROM erp.credit_requests"""
    j=json.loads(compose("exec","-T","-e","PGOPTIONS=-c default_transaction_read_only=on","postgres","psql","-XAt","-v","ON_ERROR_STOP=1","-U","postgres","-d","capstone","-c",sql))
    print(f"  SQL | {note:<30} total={j['total']}  by_key={j['by_key']}"+(f"  {j['row'][0][0]}  {j['row'][0][1]}" if j['row'] else ''))
    return j
def proxycodes():
    return re.findall(r'POST /mcp/? HTTP/[\d.]+" (\d{3})',compose("logs","--no-color","litellm"))
def mcp_count(h):
    r=client.get(host+'28114/metrics',headers=h['analyst'])
    assert r.status_code==200
    l=next((line for line in r.text.splitlines() if line.startswith('day28_mcp_calls_total{') and all(t in line for t in ('outcome="ok"','tool="create_credit_request"','role="analyst"'))),None)
    print(f"  GET :28114/metrics  HTTP {r.status_code}  "+(l or 'Chưa có mẫu create_credit_request cho analyst với outcome=ok'))
    return float(l.split()[-1]) if l else 0
def check(h,baseline):
    print("\n3. Tạo yêu cầu hai lần với cùng idempotency_key")
    print("Agent API → LiteLLM /mcp → MCP Actions → PostgreSQL, kiểm tra SQL sau từng bước.")
    print("thread_id =",thread)
    print("idempotency_key =",key)
    print("SELECT count(*) AS total, count(*) FILTER (WHERE idempotency_key = :key) AS by_key FROM erp.credit_requests;")
    print("Hai lượt dùng cùng thread, nội dung và người duyệt. Khóa tính bằng agent/api/approval.py và đối chiếu với ERP.")
    message=f"Tạo yêu cầu nâng hạn mức {intent.requested_vnd} VND cho {intent.account_id}, lý do {intent.reason}"
    print("Nội dung:",message)
    before=snapshot('Sau các lệnh bị từ chối')
    assert before==baseline and before["by_key"]==0
    n=mcp_count(h)
    for i in (1,2):
        print("Lượt",i)
        r=client.post(agent+'/chat',headers=h['analyst'],json={'thread_id':thread,'message':message})
        print(f"  POST /chat (analyst)  HTTP {r.status_code}  {r.json().get('status')}")
        assert r.status_code==200 and r.json()['status']=='approval_required'
        assert r.json()['interrupt']['action']=='create_credit_request' and all(r.json()['interrupt'][k]==v for k,v in intent.model_dump().items())
        assert snapshot('Đang chờ duyệt')==before
        payload={'thread_id':thread,'approve':True}
        if i==1:
            v=client.post(agent+'/chat/resume',headers=h['viewer'],json=payload)
            print(f"  POST /chat/resume (viewer)    HTTP {v.status_code}")
            assert v.status_code==403 and snapshot("Viewer duyệt bị từ chối")==before
        logs=proxycodes()
        r=client.post(agent+'/chat/resume',headers=h['analyst'],json=payload)
        print(f"  POST /chat/resume (analyst)   HTTP {r.status_code}  {r.json().get('status')}  {r.json().get('answer')}")
        assert r.status_code==200 and r.json()['status']=='done' and "create_credit_request" in r.json()['tool_calls']
        after=snapshot("Sau khi analyst duyệt")
        assert after['total']==baseline['total']+1 and after['by_key']==1
        rid,state,account,amount,reason,stamp=after["row"][0]
        assert rid in r.json()['answer'] and re.fullmatch(r"R-\d+",rid) and state=='submitted'
        assert rid=="R-"+str(int.from_bytes(hashlib.sha256(key.encode()).digest()[:12],"big"))
        assert (account,amount,reason)==(intent.account_id,intent.requested_vnd,intent.reason)
        if i==2: assert after==before
        print("  updated_at =",stamp)
        assert mcp_count(h)==n+i
        codes=proxycodes()[len(logs):]
        print("  POST :28108/mcp, mã HTTP theo thứ tự từ access log LiteLLM:",", ".join(codes))
        assert codes and codes[-1]=='200'
        before=after
    print("Hai lần create_credit_request thành công. Một dòng mới, cùng request_id, trạng thái và updated_at.")
    return before
if __name__=='__main__': check(login(),snapshot("Ban đầu"))
