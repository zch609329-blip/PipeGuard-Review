"""Child for a single read-only analysis. Only a small Python subset and database reads."""
import os,ast,sys,json,re,collections,math,statistics
import psycopg
def run(src,dsn,transform=None):
    tree=ast.parse(src)
    allowed=set('query query_one append extend items keys values get add update setdefault count most_common intersection union difference discard pop sort split strip replace join lower upper startswith endswith Counter defaultdict sqrt hypot isclose fabs radians sin cos atan2 pi mean median fsum'.split())
    modules={'collections':collections,'math':math,'statistics':statistics}
    with psycopg.connect(dsn,options='-c default_transaction_read_only=on -c statement_timeout=18000') as c:
        c.execute('SET TRANSACTION READ ONLY')
        schema=os.environ.get('PG_REVIEW_SCHEMA','GeoData')
        if schema not in ('GeoData','public'):raise ValueError('Invalid schema')
        c.execute(psycopg.sql.SQL('SET LOCAL search_path TO {},public').format(psycopg.sql.Identifier(schema)))
        used=[]
        def query(sql,params=None):
            if (type(sql)!=str or not re.match(r'^\s*(select|with)\b',sql,re.I) or ';' in sql.strip().rstrip(';') or
                re.search(r'\b(pg_\w+|dblink\w*|lo_\w+|set_config|query_to_xml\w*|st_asgdalraster|st_gdaldrivers|copy|execute|insert|update|delete|drop|create|alter|into|lock|call|do)\b',sql,re.I)):
                raise ValueError('Only one read-only SELECT or WITH query is supported')
            other='public' if schema=='GeoData' else 'GeoData'
            if re.search(r'(?i)\b'+other+r'"?\s*\.\s*"?(HL|WS|YS)LINE\b',sql):
                raise ValueError('Use configured schema '+schema)
            if transform is not None:sql=transform(sql)
            cur=c.execute(sql,params)
            rows=cur.fetchmany(100001)
            if len(rows)>100000:raise ValueError('Too many rows')
            used.append(sql)
            return [col.name for col in cur.description],rows
        def query_one(sql,params=None):
            rows=query(sql,params)[1]
            return rows[0] if rows else None
        import types
        modules['db_helper']=types.SimpleNamespace(query=query,query_one=query_one)
        for node in ast.walk(tree):
            if isinstance(node,(ast.ClassDef,ast.AsyncFunctionDef,ast.With,ast.Global,ast.Nonlocal,ast.Try,ast.While,ast.Match,ast.Delete,ast.Yield,ast.YieldFrom,ast.TryStar)):raise ValueError('Unsupported statement '+type(node).__name__)
            if isinstance(node,ast.Attribute) and (node.attr not in allowed or not isinstance(node.ctx,ast.Load)):raise ValueError('Unsupported attribute '+node.attr)
            if isinstance(node,ast.Name) and node.id.startswith('_') and node.id!='_':raise ValueError('Private name')
            if isinstance(node,ast.ImportFrom) and (node.module not in modules or any(a.name not in allowed for a in node.names)):raise ValueError('Unsupported import')
            if isinstance(node,ast.Import) and any(a.name not in modules for a in node.names):raise ValueError('Unsupported import')
        def load(name,*args,**kwargs):return modules[name]
        import builtins
        tools={k:getattr(builtins,k) for k in 'int float str tuple dict list set sum len range enumerate zip sorted abs round min max bool all any map filter reversed isinstance'.split()}
        tools['__import__']=load
        scope={'__builtins__':tools}
        exec(compile(tree,'analysis.py','exec'),scope)
        if not used or 'result' not in scope:raise ValueError('Query the layer, then assign result')
        return {'result':scope['result'],'queries':len(used)}
if __name__=='__main__':
    try:
        ret=run(**json.load(sys.stdin))
        out=json.dumps(ret,default=float,allow_nan=False)
        if len(out)>12000:raise ValueError('Reduce output to requested statistic')
        print(out)
    except Exception as e:
        msg=str(e).splitlines()[0][:160] if str(e) else ''
        print(json.dumps({'error':type(e).__name__+': '+msg if not re.search('password|postgresql:|token|key=',msg,re.I) else 'Execution failed'}))

