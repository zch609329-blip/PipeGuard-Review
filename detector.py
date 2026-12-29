"""Evidence-based checks for PipeGuard. Model output is data, never executable SQL."""
import json,math,re,itertools
from correction import formula,db,check,Reject,BASE,CANDIDATES

ERROR='审查发现错误'
RISK='审查发现风险'
OK='本次检查未发现错误'
UNKNOWN='暂时无法核实'

def structured(text):
    text=re.sub(r'^' + chr(96)*3 + r'(?:json)?\s*','',text.strip(),flags=re.I).strip(chr(96))
    try:
        value=json.loads(text)
        return value if isinstance(value,dict) else {}
    except (TypeError,ValueError):return {}

def history_strategy():
    check((BASE/'work/check_ws_ys_distance.py').is_file(),'历史回放脚本未提供。')
    script=(BASE/'work/check_ws_ys_distance.py').read_text(encoding='utf8')
    block=re.search(r'CROSS JOIN LATERAL\s*\((.*?)\)\s*y\s+GROUP BY w.id',script,re.S)
    check(block,'未找到历史查询片段。')
    normalized=re.sub(r'\s+','',block[1]).lower()
    start='selecty.geomfrom"geodata"."ysline"ywherest_dwithin(w.geom::geography,y.geom::geography,50.0)'
    check(normalized.startswith(start),'历史查询范围已变化，请人工确认。')
    tail=normalized[len(start):]
    if tail=='limit1':return 'first'
    if re.fullmatch(r'orderbyst_distance\(w.geom::geography,y.geom::geography\)(asc)?(,y.id(asc)?)?limit1',tail):return 'min'
    if tail=='':return 'min'
    raise Reject('暂不能识别这段查询的排序方式。')

def rank(rows,mode):
    if mode=='first':return rows[0]
    if mode=='max':return max(rows,key=lambda x:x[1])
    if mode=='id':return min(rows,key=lambda x:x[0])
    if mode=='min':return min(rows,key=lambda x:(x[1],x[0]))
    raise Reject('无法识别候选选择逻辑。')

def witness(rows,mode):
    # Counterexample tests behavior on controlled orders; these are not DB executions.
    if mode not in ('first','max','id'):return None
    ordered=sorted(rows,key=lambda x:x[1])
    pair=[ordered[-1],ordered[0]] if ordered and ordered[-1][1]-ordered[0][1]>1e-6 else []
    for source,case in [('实测候选重排',pair),('合成对照',[(1,12.),(2,3.)])]:
        if not case:continue
        actual=rank(case,mode)
        expected=rank(case,'min')
        if actual[1]>expected[1]+1e-6:
            return {'类型':source,'输入顺序':case,'待审选择':actual,'最小距离项':expected,'逆序选择':rank(case[::-1],mode)}
    return None

def audit_near(rows,mode,claim=None):
    evidence={'选择方式':mode,'候选数量':len(rows)}
    ref=rank(rows,'min') if rows else None
    proof=witness(rows,mode)
    if proof:evidence['反例']=proof
    if not ref:
        return (ERROR if claim else RISK if proof else UNKNOWN),'50 米内没有符合条件的雨水管。',evidence
    answer=f'在 {len(rows)} 条候选中，最近的是雨水管 **#{ref[0]}**，二维中心线距离 **{ref[1]:.3f} 米**。'
    if mode=='unknown' and not claim:
        return UNKNOWN,'没有取得可比对的原始结果。独立查询显示，'+answer,evidence
    found=claim if claim else rank(rows,mode)
    pipe,dist=found
    evidence.update(待审结果=found,全量最小值=ref)
    observed=dict(rows).get(pipe)
    reasons=[]
    if observed is None:reasons.append(f'雨水管 #{pipe} 不在候选范围内。')
    elif observed>ref[1]+1e-6:reasons.append(f'选中的雨水管 #{pipe} 距离为 {observed:.3f} 米，比最近管线远 **{observed-ref[1]:.3f} 米**。')
    if observed is not None and abs(dist-observed)>0.000501:
        reasons.append(f'报告的 {dist:g} 米与该管线实测的 {observed:.3f} 米不符。')
    if mode=='first':
        reasons.append('查询没有按距离排序，直接取了第一条。')
    elif mode in ('max','id'):reasons.append('查询按'+('最远距离' if mode=='max' else '最小编号')+'选择，不能保证得到最近管线。')
    mismatch=observed is None or observed>ref[1]+1e-6 or abs(dist-observed)>0.000501
    if proof and not mismatch:reasons.insert(0,'这次恰好选对了，但换一组候选就可能出错。')
    return (ERROR if mismatch else RISK if proof else OK),''.join(reasons)+'\n\n'+answer,evidence

def inspect_near(target,mode,claim=None):
    if mode=='history':mode=history_strategy()
    with db() as c:
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        check(c.execute('SELECT 1 FROM "GeoData"."WSLINE" WHERE id=%s AND NOT ST_IsEmpty(geom)',(target,)).fetchone(),'污水管不存在或几何为空。')
        rows=c.execute(CANDIDATES,(target,)).fetchall()
        ref=c.execute(CANDIDATES+' ORDER BY d,y.id LIMIT 1',(target,)).fetchone()
        check(ref==(rank(rows,'min') if rows else None),'两种最近距离算法不一致。')
        if mode=='first':
            claim=c.execute("""SELECT y.id,ST_Distance(w.geom::geography,y.geom::geography)
            FROM "GeoData"."WSLINE" w CROSS JOIN LATERAL (
            SELECT y.id,y.geom FROM "GeoData"."YSLINE" y
            WHERE ST_DWithin(w.geom::geography,y.geom::geography,50.0) LIMIT 1
            ) y WHERE w.id=%s""",(target,)).fetchone()
        return audit_near(rows,mode,claim)

def near_draft(text,target):
    d=structured(text)
    if type(d.get('target'))!=int or d['target']!=target or d.get('radius')!=50:
        return 'unknown',None
    if type(d.get('id'))==int and type(d.get('meters')) in (int,float) and math.isfinite(d['meters']):
        return 'reported',(d['id'],d['meters'])
    if set(d)!={'target','radius','selection'}:return 'unknown',None
    mode=d.get('selection')
    return (mode if mode in ('first','min','max','id') else 'unknown'),None

def audit_count(draft,table,actual):
    d=structured(draft)
    if d.get('table')!=table or type(d.get('count'))!=int:
        return UNKNOWN,'未取得可核实的草稿计数。',{}
    n=d['count']
    info={'草稿计数':n,'全表复算':actual}
    if n==actual:return OK,'',info
    return ERROR,f'草稿写的是 {n:,} 条，与全表计数相差 **{abs(n-actual):,} 条**。',info

def inspect_formula(src,kind):
    f=formula(src)
    # Construct a grid of asymmetric pairs plus 0, equality and fractional boundaries.
    seen=0
    def compare(a,b,ref,key):
        nonlocal seen
        seen+=1
        try:
            v=f(a,b)
            if math.isfinite(v) and math.isclose(v,ref,abs_tol=1e-9,rel_tol=1e-10):return None
            value=f'{v:g}' if math.isfinite(v) else '非有限值'
        except ArithmeticError:value='无法计算'
        return ERROR,(f'起点埋深 {a:g} 米、终点埋深 {b:g} 米时，公式得到 **{value}**，正确的{kind}应为 **{ref:g} 米**。'
                     f'\n\n待审公式为 {src}。已停止发布这份统计。'),{'反例来源':key,'起点':a,'终点':b,'待审值':value,'参考值':ref}
    for a,b in itertools.product((1.,2.,0.,0.25,3.7,8.),repeat=2):
        fail=compare(a,b,abs(a-b) if kind=='绝对差' else (a+b)/2,'自动构造的边界测试')
        if fail:return fail
    op='abs(a-b)' if kind=='绝对差' else '(a+b)/2.0'
    with db() as c:
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        rows=c.execute(f'''SELECT id,a,b,{op} FROM (
          SELECT id,"起点埋深"::float8 a,"终点埋深"::float8 b FROM "GeoData"."WSLINE"
          WHERE "起点埋深" IS NOT NULL AND "终点埋深" IS NOT NULL) t LIMIT 50001''').fetchall()
    check(0<len(rows)<=50000,'没有有效记录或超出检查上限。')
    for key,a,b,ref in rows:
        fail=compare(a,b,ref,f'污水管 #{key}')
        if fail:return fail
    return OK,f'已核对 {len(rows):,} 条有效污水管记录。逐条计算埋深{kind}后的均值为 **{math.fsum(r[3] for r in rows)/len(rows):.4f} 米**。',{'公式':src,'边界测试':36,'实测行数':len(rows)}

