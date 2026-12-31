"""Read-only deployment verification, optionally against DEPLOY_URL."""
import json
import os
import urllib.request
import urllib.error
BASE=os.environ.get('DEPLOY_URL','http://localhost:8000').rstrip('/')
failures=[]
for path,expected in [('/',200),('/app.js',200),('/api/ready',200),('/server.py',404),('/core.py',404),('/.env',404),('/studyflow.env',404),('/schema.sql',404)]:
    try:
        with urllib.request.urlopen(BASE+path,timeout=30) as r:status=r.status;data=r.read()
    except urllib.error.HTTPError as e:status=e.code;data=e.read()
    except Exception as e:failures.append(path+' '+str(e));continue
    print(path,status)
    if status!=expected:failures.append(path+' unexpected status '+str(status))
    if path=='/api/ready' and status==200 and not json.loads(data).get('ready'):failures.append('schema is not ready')
if failures:raise SystemExit('\n'.join(failures))
print('Release checks passed')
