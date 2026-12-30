"""Compare only arithmetic with original functions, even on minimal Python."""
from pathlib import Path
import json, subprocess, sys, types
root=Path(__file__).resolve().parents[1]
# Use the production equations and profile. Replace only data containers if Pydantic is absent.
pkg=types.ModuleType('rice')
pkg.__path__=[str(root/'ml/app/soil')]
sys.modules['rice']=pkg
try:
    import pydantic
except ImportError:
    box=types.ModuleType('rice.models')
    box.NutrientDose=box.ProductLine=types.SimpleNamespace
    sys.modules['rice.models']=box
    print('Arithmetic-only comparison using lightweight output containers.')
from rice import dose, profiles
profile=profiles.PROFILES['tn-rice-kharif-adanur']
cases=[]
for n in (180,211,230,280):
    for p in (16,20,26,30,36,47.5):
        for k in (180,230,264,280):
            oxide=p==47.5
            req=dict(n=str(n),p=str(p),k=str(k),stock='0',form='P2O5' if oxide else 'P',review=True)
            target=dose.compute_doses(profile,70,n,p*.4364 if oxide else p,k)
            prod,_=dose.to_products(target.doses,0.404686)
            cases.append((req,[round(v,1) for _,v in prod]))
script="const plan=require('./plan.js'); const rows=JSON.parse(require('fs').readFileSync(0,'utf8')); console.log(JSON.stringify(rows.map(r=>plan(r[0]).kg)))"
got=json.loads(subprocess.check_output(['node','-e',script],cwd=root/'openverse',input=json.dumps(cases),text=True))
bad=[(i,c[1],actual) for i,(c,actual) in enumerate(zip(cases,got,strict=True)) if c[1]!=actual]
print(len(cases),'input combinations for one soil series;',len(bad),'mismatches',bad[:3])
assert not bad
