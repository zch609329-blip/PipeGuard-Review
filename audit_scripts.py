import generated_review as gr
import asyncio,math,re,json,ast
from automatic import ask,INTENT,structured,contract,aggregate,distance
from correction import db,check,Reject
from detector import ERROR,OK,RISK
from endpoint_review import run_check
from script_agent import generate
def count(x):
    check(type(x)==int and x>=0,'脚本未返回可核对的单个计数，已停止发布。')
    return x
def review_nodes(spec,value,src):
    op,n,_=spec
    prec=sorted({int(i) for i in re.findall(r'\bround\s*\([^\n;]{0,115}?,\s*(\d{1,2})\s*\)',src,re.I) if int(i)<=12})[:4]
    status,body,detail=run_check((op,n,count(value)),'',prec)
    body=body.replace('原平台答案','本轮脚本结果').replace('原算法仍需看代码确认','具体原因需结合脚本判断')
    hits=re.findall(r'\b(?:round|st_astext|st_asgeojson)\s*\([^\n;]{0,100}?,\s*(\d{1,2})\s*\)',src,re.I)
    if status==ERROR and hits:
        for k in set(hits):
            if detail['其他口径对照'].get('XY 保留 '+k+' 位')==value:
                body=body.replace('具体原因需结合脚本判断',f'脚本中也存在 {k} 位精度处理')
                break
    if status==OK and re.search(r'\bround\s*\([^)]*(?:lon|lat|\bx\b|\by\b)',src,re.I):
        status=RISK;body='脚本包含坐标舍入操作，本次计数未变。\n\n'+body
    return status,body,detail

def depth_gap(text):
    t=re.sub(r'\s','',text).strip('。?？')
    m=re.fullmatch(r'(?:HLLINE|合流管)(?:图层)?(?:里|中)?[，,]?(?:起点和终点|起终点|两端)(?:的)?埋深(?:绝对差|相差|差值的绝对值)(超过|大于|小于|恰好|等于|不少于|至少|不超过)(\d+(?:\.\d+)?)(厘米|米)(?:的)?(?:管线|管段)?(?:有)?(?:多少|几)条(?:管线|管段)?',t,re.I)
    if m:
        from decimal import Decimal
        return {'超过':'>','大于':'>','小于':'<','恰好':'=','等于':'=','不少于':'>=','至少':'>=','不超过':'<='}[m[1]],Decimal(m[2])/(100 if m[3]=='厘米' else 1)

def gap_audit(spec,value,src=''):
    from decimal import Decimal
    import operator
    cmp,x=spec
    fn={'>':operator.gt,'<':operator.lt,'=':operator.eq,'>=':operator.ge,'<=':operator.le}[cmp]
    count(value)
    with db() as c:
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        rows=c.execute('SELECT "起点埋深","终点埋深" FROM "GeoData"."HLLINE" WHERE "起点埋深" IS NOT NULL AND "终点埋深" IS NOT NULL').fetchall()
        sql=f'SELECT count(*) FROM "GeoData"."HLLINE" WHERE abs("起点埋深"::text::numeric-"终点埋深"::text::numeric) {cmp} %s'
        ref=c.execute(sql,(x,)).fetchone()[0]
    exact=[fn(abs(Decimal(str(a))-Decimal(str(b))),x) for a,b in rows]
    raw=[fn(abs(a-b),float(x)) for a,b in rows]
    check(sum(exact)==ref,'两种独立复算不一致。')
    extra=''
    if sum(raw)!=ref:
        a,b=next(pair for pair,u,v in zip(rows,exact,raw) if u!=v)
        extra=f'例如 {a} 米和 {b} 米的埋深，直接用浮点数相减得到 {abs(a-b)!r} 米，十进制绝对差为 {abs(Decimal(str(a))-Decimal(str(b)))} 米。'
    diff=value!=ref
    body=f'本轮脚本得到 {value} 条。'
    direct=re.search(r'abs\s*\(\s*(?:\w+\.)?"?起点埋深"?\s*-\s*(?:\w+\.)?"?终点埋深"?\s*\)\s*[<>=]',src,re.I)
    if diff:
        cause='脚本直接对浮点埋深相减后比较，边界值出现偏差。' if direct else '结果与直接按浮点数计算一致。'
        body+=('\n\n'+cause+extra if value==sum(raw) else '与逐行统计不符。')+f'\n\n已改用十进制复算，修正了 {abs(value-ref)} 条的计数偏差。\n\n**更正结果**' 
    else:body+='十进制复算一致。'
    return ERROR if diff else OK,body+f'　两端埋深绝对差 {cmp} {x} 米的管线共 **{ref} 条**。',{'脚本结果':value,'十进制复算':ref,'复核 SQL':sql,'阈值（米）':str(x),'浮点对照':sum(raw),'有效记录':len(rows)}
def other(d,text,value):
    d=contract(dict(d),text)
    with db() as c:
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        if d['op']=='nearest':
            check(isinstance(value,dict) and type(value.get('id'))==int and type(value.get('distance')) in (int,float),'脚本未提供可复核的编号和距离。')
            return distance(c,d,{'order':'distance','claim':(value['id'],value['distance'])})
        f=d['field']
        def fn(r):
            if f=='gap':return abs(r['start']-r['end'])
            if f=='mean':return (r['start']+r['end'])/2
            return r[f]
        status,body,info=aggregate(c,d,d,fn if f else None)
    check(status==OK,'独立统计未通过，未发布结果。')
    actual=info.pop('_reference')
    ref={str(k):v for k,v in actual.items()} if d['group'] else actual.get(1,0 if d['op']=='count' else None)
    def same(a,b):
        if isinstance(b,dict):return isinstance(a,dict) and a.keys()==b.keys() and all(same(a[k],b[k]) for k in b)
        return (a is None and b is None) or type(a) in (int,float) and b is not None and math.isclose(a,b,rel_tol=1e-10,abs_tol=0 if d['op']=='count' else .00005)
    ok=same(value,ref)
    desc='脚本结果与独立复算一致。' if ok else ('脚本分组统计与复算不一致。' if isinstance(value,dict) else f'脚本结果 {value} 与复算不一致。')+'已按问题条件重新统计，更正结果如下。'
    return OK if ok else ERROR,desc+'\n\n'+body,info
def threshold(text):
    t=re.sub(r'\s','',text).strip('。?？')
    m=re.fullmatch(r'(HLLINE|合流管|WSLINE|污水管|YSLINE|雨水管)(?:图层)?(?:里|中)?[，,]?(起点埋深|终点埋深|管线长度)在?(\d+(?:\.\d+)?)米(以上|以下)的?(?:管线|管段)?(?:有)?(?:多少|几)条(?:管线|管段)?',t,re.I)
    if not m:return
    layer={'合流管':'HLLINE','污水管':'WSLINE','雨水管':'YSLINE'}.get(m[1],m[1].upper())
    f={'起点埋深':'start','终点埋深':'end','管线长度':'length'}[m[2]]
    return dict(layer=layer,op='count',where=[[f,'>=' if m[4]=='以上' else '<=',float(m[3])]]),m
async def inspect_script(req,spec,gap,candidate):
    value,src,meta=candidate
    text=req.message
    prev=[x.content for x in req.history if x.role=='user' and x.content!=text]
    if prev and re.match(r'^(那|再|换成|改成|改为|它|这些|其中|上述|刚才|前面|还是|同样|继续)',text.strip()):text='前一问：'+prev[-1][:400]+'\n当前问题：'+text
    layer=gr.eligible(text)
    fixed=threshold(text)
    if spec:out=await asyncio.to_thread(review_nodes,spec,value,src)
    elif gap:
        out=await asyncio.to_thread(gap_audit,gap,value,src)
        out=await asyncio.to_thread(gr.common,out,'HLLINE',src,meta,gap,None)
    elif layer and gr.complex_count(text) and not fixed:
        out=await gr.novel(text,layer,candidate)
    else:
        d=fixed[0] if fixed else structured(await ask(INTENT,text))
        try:
            check(d.get('op') not in ('unknown','chat',None),'已运行脚本，但目前无法独立核实这项分析，未发布数字。')
            out=await asyncio.to_thread(other,d,text,value)
        except Reject:
            if not layer or fixed:raise
            out=await gr.novel(text,layer,candidate)
        if fixed:
            m=fixed[1]
            s,b,e=out
            b=f'“{m[3]} 米{m[4]}”按包含等于 {m[3]} 米统计。\n\n'+b
            out=await asyncio.to_thread(gr.common,(s,b,e),d['layer'],src,meta,None,fixed)
    status,body,info=out
    meta['脚本结果']=value
    return status,body,dict(meta,**info)
