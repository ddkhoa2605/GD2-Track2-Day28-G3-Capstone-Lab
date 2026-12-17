import asyncio, httpx, json, re, uuid, sys, os
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from a2a import env
from pathlib import Path
host="http://127.0.0.1:"
agent=host+"28101"
client=httpx.Client(timeout=60,trust_env=False)
roles=('viewer','analyst')
def login():
    headers={}
    for role in roles:
        r=client.post(agent+'/auth/login',json={"username":role,"password":env[role.upper()+"_PASSWORD"]})
        print(f"POST :28101/auth/login  {role:<8} HTTP {r.status_code}")
        assert r.status_code==200 and r.json()['role']==role
        headers[role]={"Authorization":"Bearer "+r.json()["access_token"]}
    return headers

async def listing(headers):
    print("\n1. Công cụ qua LiteLLM")
    print("POST :28108/mcp  |  virtual key agent-api và JWT analyst")
    calls=[]
    async def track(r):
        if r.request.method=='POST':
            m=json.loads(r.request.content).get('method')
            calls.append((m,r.status_code))
            print(f"  {m:<28} HTTP {r.status_code}")
    auth={"x-litellm-api-key":"Bearer "+env["LITELLM_KEY_AGENT"]}
    for alias in ['mcp_data','mcp_actions','mcp_knowledge']:
        auth[f'x-mcp-{alias}-authorization']=headers['analyst']['Authorization']
    async with httpx.AsyncClient(headers=auth,timeout=35,event_hooks={'response':[track]},trust_env=False) as h:
        async with streamable_http_client(host+"28108/mcp",http_client=h) as (read,send,_):
            async with ClientSession(read,send) as sess:
                await sess.initialize()
                tools=[t.name for t in (await sess.list_tools()).tools]
    print("tools/list:",len(tools),"công cụ")
    for t in sorted(tools): print('  '+t)
    assert ("tools/list",200) in calls
    assert len(tools)==8 and {t.rsplit("-",1)[-1] for t in tools}=={'describe_dataset','read_crm','read_erp','get_lineage','query_gold','search_documents','get_document','create_credit_request'}

def reads(headers,account,write):
    print("\n2. Kiểm tra quyền tại Agent API và trực tiếp tại từng MCP")
    print("POST :28101/tools/call (backend) | POST /mcp tools/call (trực tiếp)")
    print("MCP Data :28112  |  Knowledge :28113  |  Actions :28114")
    print("HTTP 200 với isError=true là lỗi ở mức công cụ. POST /tools/call không cho phép ghi trực tiếp.")
    print("Đầu vào: account_id="+account+", limit=1. search_documents: category=credit, top_k=20.")
    print("DOC-CREDIT-05 yêu cầu min_role=analyst. Kiểm tra quyền bằng kết quả search và get_document.")
    print(f"{'Tool':<24} {'Vai trò':<9} {'Backend':<9} {'MCP':<6} {'isError':<9} Kết quả")
    for tool,port,args in [
        ("read_crm",28112,{"account_id":account,"limit":1}),
        ("read_erp",28112,{"account_id":account,"limit":1}),
        ("search_documents",28113,{"query":"Đối chiếu dư nợ trước khi duyệt","category":"credit","top_k":20}),
        ("get_document",28113,{"doc_id":"DOC-CREDIT-05"}),
        ("create_credit_request",28114,write),
    ]:
        for role in roles:
            parameters={"name":tool,"arguments":args}
            r=client.post(agent+"/tools/call",headers=headers[role],json={"tool":tool,"args":args})
            m=client.post(host+str(port)+"/mcp",headers={**headers[role],"Accept":"application/json, text/event-stream"},json={"jsonrpc":"2.0","id":1,"method":"tools/call","params":parameters})
            result=m.json()["result"]
            error=bool(result.get('isError'))
            print(f"{tool:<24} {role:<9} {r.status_code:<9} {m.status_code:<6} {str(error).lower():<9}",end=" ",flush=True)
            assert m.status_code==200
            deny=(role=='viewer' and tool in ('read_erp','get_document')) or tool=='create_credit_request'
            if deny:
                text=result["content"][0]["text"]
                print(text[:110])
                assert error and not result.get("structuredContent")
                assert not re.search(r"\bO-\d+\b",text+r.text)
                if tool=='get_document':
                    assert 'Không tìm thấy' in text and r.status_code in [403,404,503] and 'Đối chiếu dư nợ' not in r.text
                else:
                    assert 'Forbidden' in text and r.status_code==403
                continue
            assert not error and r.status_code==200,tool
            data=result["structuredContent"]
            back=r.json()['result']
            if tool=='search_documents':
                ids={d['doc_id'] for d in data['documents']}
                assert ids=={d['doc_id'] for d in back["documents"]} and ids
                docs=json.loads(Path("data/generator/documents.json").read_text())
                wanted={d["id"] for d in docs if d['category']=='credit' and (d['min_role']=='viewer' or d["min_role"]==role)}
                assert ids==wanted
                print(f"{len(ids)} tài liệu, "+('có' if 'DOC-CREDIT-05' in ids else 'không có')+" DOC-CREDIT-05")
            elif tool=='get_document':
                assert data==back and data['doc_id']==args['doc_id']
                print(data['doc_id'])
            elif tool=='read_crm':
                assert data==back and data['accounts'][0]['id']==account
                print(data['accounts'][0]['id'])
            else:
                assert data==back and data['orders'][0]['account_id']==account
                print(data['orders'][0]['id'])
    print("Cột Backend và MCP là mã HTTP. Hai đường đọc được phép đã trả dữ liệu khớp nhau.")
    print("Backend chuyển lỗi không tìm thấy tài liệu từ MCP thành lỗi dịch vụ khi viewer tra ID bị giới hạn.")
if __name__=="__main__":
    h=login()
    asyncio.run(listing(h))
    reads(h,"C-1001",dict(account_id="C-1001",requested_vnd=2000000,reason="Đối soát CP4",idempotency_key=uuid.uuid4().hex))
