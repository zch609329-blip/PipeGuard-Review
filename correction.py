"""Output checks and repairs. No user or model SQL is run."""
from pathlib import Path
import ast, math, operator, re, json, os, httpx
from app.db.connection import get_pool
from app.core.config import settings
from psycopg import sql

BASE=Path(__file__).parent
class Reject(Exception):pass
def check(ok,msg):
    if not ok:raise Reject(msg)

def db():
    return get_pool().connection(timeout=5)

def count_check(table):
    with db() as c:
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        q=sql.Identifier('GeoData',table)
        total=c.execute(sql.SQL('SELECT count(*) FROM {}').format(q)).fetchone()[0]
        with c.cursor(name='pg_verify') as cur:
            cur.execute(sql.SQL('SELECT 1 FROM {}').format(q))
            check(sum(1 for _ in cur)==total,'逐行复算与记录数不一致。')
        return total

CANDIDATES='''SELECT y.id, ST_Distance(w.geom::geography,y.geom::geography) AS d
FROM "GeoData"."WSLINE" w CROSS JOIN "GeoData"."YSLINE" y
WHERE w.id=%s AND ST_DWithin(w.geom::geography,y.geom::geography,50.0)'''
def nearest(target,old=False):
    if old:
        check((BASE/'work/check_ws_ys_distance.py').is_file(),'历史回放脚本未提供。')
        script=(BASE/'work/check_ws_ys_distance.py').read_text(encoding='utf8')
        block=re.search(r'CROSS JOIN LATERAL\s*\((.*?)\)\s*y\s+GROUP BY w.id',script,re.S)
        check(block and 'LIMIT 1' in block[1] and 'ORDER BY' not in block[1] and '50.0' in block[1],'历史查询已变更，不能套用该修复。')
    with db() as c:
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        check(c.execute('SELECT 1 FROM "GeoData"."WSLINE" WHERE id=%s AND NOT ST_IsEmpty(geom)',(target,)).fetchone(),'污水管不存在或几何为空。')
        rows=c.execute(CANDIDATES,(target,)).fetchall()
        fixed=CANDIDATES+' ORDER BY d ASC, y.id ASC LIMIT 1'
        candidate=c.execute(fixed,(target,)).fetchone()
        check(candidate==min(rows,key=lambda t:(t[1],t[0]),default=None),'排序结果与全体候选复算不一致。')
        first=None
        if old:
            first=c.execute("""SELECT y.id,ST_Distance(w.geom::geography,y.geom::geography)
                FROM "GeoData"."WSLINE" w CROSS JOIN LATERAL (
                SELECT y.id,y.geom FROM "GeoData"."YSLINE" y
                WHERE ST_DWithin(w.geom::geography,y.geom::geography,50.0) LIMIT 1
                ) y WHERE w.id=%s""",(target,)).fetchone()
        return candidate,len(rows),first,fixed

# A deliberately small arithmetic interpreter. No eval, attributes, indexing, imports or I/O.
BIN={ast.Sub:operator.sub,ast.Add:operator.add,ast.Mult:operator.mul,ast.Div:operator.truediv}
def formula(src):
    check(isinstance(src,str) and 0<len(src)<=100,'修正表达式长度不符合要求。')
    try:tree=ast.parse(src.strip(),mode='eval').body
    except SyntaxError:raise Reject('修正表达式语法无效。')
    check(len(list(ast.walk(tree)))<=32,'表达式过于复杂。')
    def compile_term(n):
        if isinstance(n,ast.Name) and n.id in ('a','b'):
            return (lambda a,b:a) if n.id=='a' else (lambda a,b:b)
        if isinstance(n,ast.Constant) and type(n.value) in (float,int) and abs(n.value)<=1000:
            return lambda a,b:n.value
        if isinstance(n,ast.BinOp) and type(n.op) in BIN:
            left,right=compile_term(n.left),compile_term(n.right)
            return lambda a,b:BIN[type(n.op)](left(a,b),right(a,b))
        if isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and n.func.id=='abs' and len(n.args)==1 and not n.keywords:
            arg=compile_term(n.args[0])
            return lambda a,b:abs(arg(a,b))
        raise Reject('纠错代码含有未授权操作，未执行。')
    return compile_term(tree)

def depth(src,kind):
    fn=formula(src)
    checks=[(2.,1.),(1.,2.),(0.,0.),(0.,4.),(3.5,3.5),(1.2,3.7)]
    for a,b in checks:
        ref=abs(a-b) if kind=='绝对差' else (a+b)/2
        if not math.isclose(fn(a,b),ref,abs_tol=1e-9):return None
    operation='ABS(a-b)' if kind=='绝对差' else '(a+b)/2.0'
    with db() as c:
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        rows=c.execute(f'''SELECT a,b,{operation} FROM (
            SELECT "起点埋深"::float8 a,"终点埋深"::float8 b FROM "GeoData"."WSLINE"
            WHERE "起点埋深" IS NOT NULL AND "终点埋深" IS NOT NULL
        ) t''').fetchall()
        check(0<len(rows)<=50000,'缺少有效样本或超出复核上限。')
        vals=[]
        for a,b,ref in rows:
            v=fn(a,b)
            if not math.isfinite(v) or not math.isclose(v,ref,abs_tol=1e-9,rel_tol=1e-10):return None
            vals.append(v)
        return len(rows),math.fsum(vals)/len(vals)

async def expression(kind,bad=None):
    task='计算每条管线起终点埋深的'+kind+'。变量 a 表示起点埋深，b 表示终点埋深。'
    if bad:task+='原表达式 '+bad+' 未通过独立测试。请重新生成正确表达式，考虑交换两端、相等和零值。'
    async with httpx.AsyncClient(timeout=45) as client:
        r=await client.post(os.environ['ANTHROPIC_BASE_URL'].rstrip('/')+'/v1/messages',
            headers={'x-api-key':os.environ['ANTHROPIC_API_KEY'],'anthropic-version':'2023-06-01'},
            json={'model':settings.agent_model,'max_tokens':1600,
                'system':'仅输出一行可运行的Python数值表达式，允许a、b、加减乘除、括号、abs、数字。禁止代码围栏、赋值及解释。',
                'messages':[{'role':'user','content':task}]})
        r.raise_for_status()
        return next(x['text'] for x in r.json()['content'] if x['type']=='text').strip().strip(chr(96)).removeprefix('python').strip()

