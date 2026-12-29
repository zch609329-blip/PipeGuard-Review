"""Replay the actual model script on one synthetic row at a time, without writing to any database."""
import os,json,sys,re,math
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from script_worker import run
TABLE=re.compile(r'(?i)\bFROM\s+(?:(?:"GeoData"|GeoData|"public"|public)\s*\.\s*)?"?(HLLINE|WSLINE|YSLINE)"?(?=\s|;|$|\))')
def rewrite(sql,row,layer):
    # Only a single base relation. Decline joins, nested SQL and ambiguous substitutions.
    if len(TABLE.findall(sql))!=1 or TABLE.findall(sql)[0].upper()!=layer or re.search(r"(?i)\b(join|union|with|except|intersect|into|lateral|offset|limit)\b|--|/\*|\$|;.+",sql.strip()) or len(re.findall(r'(?i)\b(?:from|select)\b',sql))!=2:
        raise ValueError('Unsupported query for single-table replay')
    tail=TABLE.split(sql)[-1]
    if ',' in re.split(r'(?i)\b(where|group|order|having)\b',tail)[0]:raise ValueError('Multiple relations')
    if not all(type(x) in (int,float) and math.isfinite(x) and abs(x)<=100000 for x in row) or len(row)!=3:raise ValueError('invalid fixture')
    types=json.loads(os.environ.get('PG_REVIEW_TYPES','{}')).get(layer,['double precision']*3)
    if len(types)!=3 or not all(t in ('double precision','numeric','real') for t in types):raise ValueError('Invalid type')
    source='(SELECT 1::int AS id,'+','.join(str(x)+'::'+t+' AS "'+k+'"' for x,t,k in zip(row,types,('起点埋深','终点埋深','管线长度')))+')'
    alias=' AS "'+layer+'"' if re.match(r'(?i)^\s*(where\b|group\b|order\b|having\b|;|$)',tail) else ''
    return TABLE.sub(lambda m:'FROM '+source+alias,sql)
def replay(src,dsn,rows,layer):
    if not 1<=len(rows)<=48:raise ValueError()
    answers=[]
    for row in rows:
        result=run(src,dsn,lambda sql:rewrite(sql,row,layer))
        v=result['result']
        if type(v)!=int or v not in (0,1):raise ValueError('Not a binary count')
        answers.append(v)
    return answers
if __name__=='__main__':
    try:print(json.dumps(replay(**json.load(sys.stdin))))
    except Exception as exc:print(json.dumps({'error':type(exc).__name__}))

