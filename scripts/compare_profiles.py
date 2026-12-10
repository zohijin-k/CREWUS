"""Compare same video observation across actual compact-model traces (not draft quality)."""
import json
from pathlib import Path
import sys
base=Path(sys.argv[1] if len(sys.argv)>1 else 'artifacts/run-local-compact')
def read(case):
    r=json.loads((base/f'{case}.json').read_text()); ctx=next(json.loads(t['result']) for t in r['tool_trace'] if t.get('tool_result')=='get_review_context'); return ctx,r['decisions']
a,da=read('new'); b,db=read('other_coach')
row={'same_evidence':a['evidence']==b['evidence'],'same_objective_analysis':a['analysis']==b['analysis'],'different_explicit_focus':a['coach']!=b['coach'],'different_drafts':bool(da and db and da[0].get('draft')!=db[0].get('draft')),'note':'This is a comparison of tool outputs and texts, not proof of appropriate tactical quality or learned memory.'}
print(json.dumps(row,indent=2))
