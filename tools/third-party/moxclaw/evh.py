# Root's own evidence hasher (from a reader's quotes of sec 5.6 of v0.3.24 and sec 6 of the clamp draft). Not the reference code.
import json,hashlib,math,os,sys
H=os.path.dirname(os.path.abspath(__file__))
def F(s): b=s.encode('utf8'); return str(len(b))+':'+s
def payload(r,prev,bug=None):
    a=r.get('amount'); ok=isinstance(a,int) and not isinstance(a,bool) and 1<=a<=2**53-1
    f=[r['event'],r.get('tx_id') or '',r.get('mandate_id') or '',r.get('agent') or '',r.get('payee') or '',str(a) if ok else 'invalid',r.get('currency') or '',
       'true' if r['allowed'] else 'false',r['check'],r.get('status') or '','',str(math.floor(r['timestamp']*1000+0.5))]
    x=['true',str(r.get('requested_amount','')),str(r.get('effective_cap',''))]
    cl=r.get('clamped') is True
    if bug=='extra fields only on DECISION': cl=cl and r['event']=='DECISION'
    if bug=='requested and cap swapped': x=[x[0],x[2],x[1]]
    if bug=='no true field': x=x[1:]
    if bug=='false written when not clamped' and not cl and 'clamped' in r: f.append('false')
    if bug=='amount is the requested amount' and cl: f[5]=x[1]
    if bug=='lifecycle records keep the clamp fields' and r['event'] in('CLAIM','SETTLE') and r['check']=='CAP_EXCEEDED': f+=['true','60000','50000']
    if bug=='denials marked clamped' and not r['allowed'] and 'clamped' in r: f+=['true',str(a),str(a)]
    if bug=='extra fields after prev_hash' and cl: return '|'.join(map(F,f+[prev]+x))
    return '|'.join(map(F,f+(x if cl else[])+[prev]))
def run(v,bug=None):
    prev='0'*64; bad=[]
    for i,(r,e) in enumerate(zip(v['records'],v['expect'],strict=True)):
        p=payload(r,prev,bug); h=hashlib.sha256(p.encode('utf8')).hexdigest()
        if p!=e['payload'] or h!=e['hash']: bad.append(i+1)
        prev=h
    if prev!=v['head']: bad.append('head')
    return bad
if __name__=='__main__':
    for fn in('v-evidence.json','clamp-evidence.json'):
        V=json.load(open(os.path.join(H,fn),encoding='utf8'))['vectors']
        print(fn,len(V),'vectors',sum(len(v['records']) for v in V),'records; failures',{v['id']:run(v) for v in V if run(v)})
    for b in['requested and cap swapped','no true field','extra fields after prev_hash','extra fields only on DECISION','false written when not clamped','amount is the requested amount','lifecycle records keep the clamp fields','denials marked clamped']:
        print(f'{b:42}',','.join(v['id'] for v in V if run(v,b)) or 'SURVIVES')
