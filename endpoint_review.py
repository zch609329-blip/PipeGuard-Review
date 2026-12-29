"""Exact XY endpoint audit. No execution of model strings, writes or geometry export."""
import ast,asyncio,re
from collections import defaultdict,Counter
from decimal import Decimal,ROUND_HALF_UP
from automatic import ask
from correction import db,check,Reject
from detector import ERROR,OK,RISK,UNKNOWN

def identify(text):
    msg=re.sub(r'\s+','',text).strip('。?？')
    claim=None
    given=re.search(r'[。？?；;，,](?:原平台|原回答|旧平台)(?:答|给出|统计为|的结果是|结果为|是|为)[：:]?(\d{1,7})个?$',msg)
    if given:
        claim=int(given[1]);msg=msg[:given.start()]
    if not re.search('HLLINE|合流管',msg,re.I) or not re.search('起终点|端点|起点和终点|起点与终点|起点、终点',msg):return
    if not re.search('平面|二维|XY',msg,re.I) or not re.search('节点|位置|端点|去重',msg):return
    if re.search('容差|四舍五入|取整|小数|保留|附近|距离|经度|纬度|选区|材质|管径|厘米|毫米|三维|高程|小区|范围|重复率|分别|管线长度|米内|起点埋深|雨水|污水|不连接|排除|交叉|中间|内部|比例|占比|分区|分组|坐标值|清单|坐标列表|列出',msg):
        raise Reject('这项检查只支持全图层、以原始 XY 完全相同为同一点的端点计数。请明确是否需要容差或其他条件。')
    check(not re.search('相交|接触|管线对|多少对|不超过|不多于|不低于|不高于|不足|多于|以外|或|埋深|编号|半径|坐标系转换',msg),'暂不能核对这项附加条件。')
    match=re.search(r'(至少|不少于|恰好|刚好|正好|只|仅|最多|超过|大于|小于|少于|至多|等于)?(?:连接了?|连着|接有)?(至少|不少于|恰好|刚好|正好|只|仅|最多|超过|大于|小于|少于|至多|等于)?([一二两三四五六七八九十]|\d+)(?:条|根)(?:不同的?)?(?:合流)?管线?(以上|以下)?',msg)
    op,n='all',0
    if match:
        a,b,num,post=match.groups()
        sign=b or a or post
        check(not(post and (a or b)),'连接条件不明确。')
        op='ge' if sign in ('至少','不少于','以上') else 'le' if sign in ('最多','至多','以下') else 'gt' if sign in ('超过','大于') else 'lt' if sign in ('小于','少于') else 'eq'
        n=int(num) if num.isdigit() else 2 if num=='两' else '〇一二三四五六七八九十'.index(num)
        check(0<n<=100 and not re.search(r'[一二两三四五六七八九十\d]+条',msg[match.end():]) and not re.search('[一二三四五六七八九十]{2}',msg),'请一次指定一个连接数量。')
    elif re.search('连接|连着|悬挂|孤立|度数|仅|只算起点',msg):
        raise Reject('请写明要统计的连接管线数，例如“至少三条不同的管线”。')
    return op,n,claim

def score(hist,op,n):
    return sum(v for k,v in hist.items() if {'all':True,'eq':k==n,'ge':k>=n,'le':k<=n,'gt':k>n,'lt':k<n}[op])

def histogram(rows,axes='xy',digits=None,distinct=True):
    nodes=defaultdict(set)
    for i,(pid,*xyzm) in enumerate(rows):
        coords=[xyzm['xyzm'.index(a)] for a in axes]
        if digits is not None:
            coords=[Decimal(str(v)).quantize(Decimal(1).scaleb(-digits),rounding=ROUND_HALF_UP) if v is not None else None for v in coords]
        nodes[tuple(coords)].add(pid if distinct else i)
    return Counter(map(len,nodes.values()))

def read_plan(src):
    check(len(src)<=240,'节点计算代码太长。')
    try:
        tree=ast.parse(src,mode='eval').body
        check(isinstance(tree,ast.Call) and isinstance(tree.func,ast.Name) and tree.func.id=='nodes','表达式无效')
        check(not tree.args and len(tree.keywords)==5,'参数无效')
        p={k.arg:ast.literal_eval(k.value) for k in tree.keywords}
        check(set(p)=={'axes','digits','op','n','distinct'},'参数无效')
        check(p['axes'] in ('xy','xyz','xym','xyzm'),'参数无效')
        check(p['digits'] is None or type(p['digits'])==int and 0<=p['digits']<=12,'参数无效')
        check(p['op'] in ('all','eq','ge','le','gt','lt'),'参数无效')
        check(type(p['n'])==int and 0<=p['n']<=100 and type(p['distinct'])==bool,'参数无效')
        return p
    except Exception:raise Reject('不能安全解释模型草稿，未执行。')

def run_check(spec,src,precisions=()):
    op,n,claim=spec
    with db() as c:
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        total,valid=c.execute('''SELECT count(*),count(*) filter(where NOT ST_IsEmpty(geom) AND ST_NumGeometries(geom)=1 AND ST_NPoints(geom)=2 AND ST_SRID(geom)=4490) FROM "GeoData"."HLLINE"''').fetchone()
        check(0<total==valid<=50000,'数据存在空几何、多段线或中间顶点，需要重新确认计数口径。')
        rows=c.execute('''SELECT id,ST_X(p.geom),ST_Y(p.geom),ST_Z(p.geom),ST_M(p.geom)
            FROM "GeoData"."HLLINE" h CROSS JOIN LATERAL ST_DumpPoints(h.geom) p''').fetchall()
        hist=dict(c.execute('''WITH ends AS (
          SELECT id,ST_StartPoint(ST_GeometryN(geom,1)) pt FROM "GeoData"."HLLINE"
          UNION ALL
          SELECT id,ST_EndPoint(ST_GeometryN(geom,1)) pt FROM "GeoData"."HLLINE"
        ), degrees AS (
          SELECT COUNT(DISTINCT id) d FROM ends GROUP BY ST_AsBinary(ST_Force2D(pt))
        ) SELECT d,count(*) FROM degrees GROUP BY d''').fetchall())
    py=histogram(rows)
    check(len(rows)==total*2 and hist==dict(py),'数据库与逐坐标复算不一致，已停止。')
    ref=score(hist,op,n)
    other=lambda axes,digits:score(histogram(rows,axes,digits),op,n)
    alt={f'XY 保留 {k} 位':other('xy',k) for k in sorted({6,7,*precisions})}
    alt['按 XYZM 区分']=other('xyzm',None)
    evidence={'数据源':'GeoData.HLLINE','管段':total,'端点记录':len(rows),'原始 XY 位置':sum(hist.values()),'连接度分布':hist,'复算结果':ref,'其他口径对照':alt}
    changes=[]
    kind='原平台答案' if claim is not None else '本轮模型草稿'
    if claim is not None:
        before=claim
    else:
        p=read_plan(src)
        evidence['生成代码']=src
        before=score(histogram(rows,p['axes'],p['digits'],p['distinct']),p['op'],p['n'])
        if p['axes']!='xy':changes.append('草稿引入了平面坐标以外的维度')
        if p['digits'] is not None:changes.append(f"草稿擅自把坐标保留到 {p['digits']} 位小数")
        if p['op']!=op or (op!='all' and p['n']!=n):changes.append('连接数量条件不一致')
        if not p['distinct'] and op!='all':changes.append('未按管线编号去重')
    evidence['待核数字']=before
    desc='不同端点位置' if op=='all' else '连接'+dict(eq='恰好',ge='至少',le='至多',lt='少于',gt='超过')[op]+str(n)+' 条不同管线的端点位置'
    reason='；'.join(changes)
    if before!=ref:
        status=ERROR
        if not reason:
            similar=[name for name,v in alt.items() if v==before]
            reason='与“'+similar[0]+'”的结果相同，原算法仍需看代码确认' if similar else '与原始 XY 逐点计数不符'
        body=f'{kind}为 {before:,} 个，{reason}。已按原始 XY 重新计算，相差 **{abs(before-ref):,} 个**。'
    elif changes:
        status=RISK
        body=reason+'。本次数字相同，已按原始 XY 重新计算。'
    else:status=OK;body=f'{kind}与独立复算一致。'
    result=f'{desc}共 **{ref:,} 个**。'
    if status==ERROR:result='更正结果：'+result
    return status,f'{body}\n\n{result}\n\n共 {total:,} 条管线。仅合并原始 XY 完全相同的端点，按不同管线编号计数。',evidence

async def endpoint_answer(text,spec):
    src=''
    if spec[2] is None:
        src=await ask('''为 HLLINE 管线端点分析生成一行受限 Python 表达式。仅输出 nodes(axes=...,digits=...,op=...,n=...,distinct=...)，五个参数都必填。axes 取字符串 xy、xyz、xym、xyzm，digits 为坐标保留的小数位数或 None 表示原始精度。op 字符串 all 为所有节点，eq 为连接数量等于，ge/le/gt/lt 为相应比较。n 是管线条数整数，全部时为 0。distinct 为 True 表示每位置按不同管线 id 计数，为 False 表示按端点出现次数。只按本轮问题选取方案。''',text)
    return await asyncio.to_thread(run_check,spec,src)


