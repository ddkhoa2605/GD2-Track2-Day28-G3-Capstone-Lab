from pathlib import Path
import os, httpx, uuid, json, re
env=dict(s.split("=",1) for s in Path(".env").read_text().splitlines() if s and not s.startswith("#") and "=" in s)
def check():
    host = 'http://127.0.0.1:28111'
    h = {'Authorization':'Bearer ' + env['A2A_TOKEN']}
    question = os.getenv("CP4_QUERY","Trần hạn mức tín dụng theo phân khúc SME, mid và enterprise là bao nhiêu? Trả lời một câu và trích mã tài liệu nguồn dạng [DOC-...].")
    def metrics(label):
        r=httpx.get(host+'/metrics',headers=h,trust_env=False)
        print(label,'GET /metrics HTTP',r.status_code,flush=True)
        assert r.status_code==200
        lines=[x for x in r.text.splitlines() if x.startswith('day28_a2a_tasks_total{')]
        for x in lines: print('  '+x)
        if not lines: print("  day28_a2a_tasks_total chưa có mẫu theo outcome")
        return {l.split('"')[1]:float(l.split()[-1]) for l in lines}
    print('A2A | Research Agent | 127.0.0.1:28111')
    r=httpx.get(host+'/.well-known/agent-card.json',trust_env=False)
    print('GET /.well-known/agent-card.json (công khai) HTTP',r.status_code,r.json()['name'],r.json()['skills'][0]['id'])
    assert r.status_code==200 and r.json()['skills'][0]['id']=='policy-research'
    before=metrics('Trước        ')
    i=uuid.uuid4().hex
    rpc={"jsonrpc":"2.0","id":i,"method":"message/send","params":{"message":{"messageId":i,"role":"user","parts":[{"kind":"text","text":question}]}}}
    print("Câu hỏi:",question)
    r=httpx.post(host+'/',json=rpc,trust_env=False,timeout=65)
    print('POST / message/send (thiếu token) HTTP',r.status_code,r.json().get('error'),flush=True)
    assert r.status_code==401
    assert metrics('Thiếu token  ')==before
    r=httpx.post(host+'/',json=rpc,headers=h,timeout=65,trust_env=False)
    task=r.json()["result"]
    print('POST / message/send (có token) HTTP',r.status_code,'state='+task['status']['state'],'task_id='+task['id'],flush=True)
    end=metrics('Có token     ')
    assert r.status_code==200 and task["status"]["state"]=="completed" and end.get("completed",0)==before.get("completed",0)+1
    assert end.get('failed',0)==before.get('failed',0)
    art={a["name"]:a["parts"][0] for a in task["artifacts"]}
    sources=art['sources']['data']['doc_ids']
    answer=art['answer']['text']
    print("answer:",answer)
    print("sources:",', '.join(sources))
    assert "DOC-CREDIT-02" in sources and all('['+s+']' in answer for s in sources)
if __name__=='__main__': check()
