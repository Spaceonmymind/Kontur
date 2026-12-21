#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Validate F-01 references and the supported subset of the manifest JSON Schema."""
import argparse,collections,copy,hashlib,json,re
from pathlib import Path

def load(p):return json.loads(p.read_text(encoding='utf-8'))
def validate(instance,schema,path='$'):
 errors=[];typ=schema.get('type');types={'object':dict,'array':list,'string':str,'boolean':bool,'integer':int}
 if typ in types and not isinstance(instance,types[typ]):return [path+': expected '+typ]
 if typ=='string':
  if len(instance)<schema.get('minLength',0):errors.append(path+': too short')
  if 'pattern' in schema and not re.search(schema['pattern'],instance):errors.append(path+': invalid pattern')
 if typ=='array':
  if len(instance)<schema.get('minItems',0):errors.append(path+': too few items')
  for i,v in enumerate(instance):errors+=validate(v,schema.get('items',{}),path+'['+str(i)+']')
 if typ=='object':
  for k in schema.get('required',[]):
   if k not in instance:errors.append(path+': missing '+k)
  for k,v in instance.items():
   if k in schema.get('properties',{}):errors+=validate(v,schema['properties'][k],path+'.'+k)
   elif schema.get('additionalProperties') is False:errors.append(path+': unexpected '+k)
 return errors

def main():
 ap=argparse.ArgumentParser();ap.add_argument('--root',type=Path,default=Path('.'));ap.add_argument('--out',type=Path,default=Path('docs/model'));ap.add_argument('--repeat',type=Path);a=ap.parse_args();root=a.root.resolve();d=a.out;old=root/'docs/audit';names=['MODEL_MANIFEST.json','PARAMETER_REGISTRY.json','PARAMETER_GROUPS.json','FORMULA_CATALOG.json','METRIC_REGISTRY.json','INPUT_POLICY.json','MODEL_CONTRACT.schema.json'];xs={n:load(d/n) for n in names};errors=[];schema=xs[names[6]];manifest=xs[names[0]];envelope={'manifest':manifest,'parameters':xs[names[1]],'groups':xs[names[2]],'formulas':xs[names[3]],'metrics':xs[names[4]],'policy':xs[names[5]]};errors+=validate(envelope,schema);neg=copy.deepcopy(envelope);neg['manifest'].pop('model_id');assert validate(neg,schema), 'schema negative check missing required failed';neg=copy.deepcopy(envelope);neg['manifest']['source_workbook_sha256']='bad';assert validate(neg,schema), 'schema negative check pattern failed'
 if a.repeat:
  for n in names:
   if hashlib.sha256((d/n).read_bytes()).digest()!=hashlib.sha256((a.repeat/n).read_bytes()).digest():errors.append('repeat mismatch '+n)
 params=xs[names[1]]['parameters'];groups=xs[names[2]]['parameter_groups'];rules=xs[names[3]]['rules'];metrics=xs[names[4]]['metrics'];policy=xs[names[5]];uids=lambda vals:len(vals)==len(set(vals));pids=[x['parameter_id'] for x in params];rids=[x['formula_id'] for x in rules];mids=[x['metric_id'] for x in metrics];gids=[x['group_id'] for x in groups]
 if not all(uids(a) for a in [pids,rids,mids,gids]):errors.append('duplicate IDs')
 if len(params)!=972:errors.append('parameter count')
 prior=load(old/'F-00.3_PARAMETER_REGISTRY.json')['parameters'];priorids={p['parameter_id'] for p in prior}
 if len(priorids)!=902 or not priorids.issubset(pids):errors.append('902 missing')
 green={p['parameter_id'] for p in prior if p['candidate_origin']=='green'}
 if len(green)!=87 or not green.issubset(pids):errors.append('green content missing')
 empty=xs[names[1]]['empty_green_cells'];counts=collections.Counter(x['classification'] for x in empty)
 if len(empty)!=849 or counts!={'POTENTIAL_INPUT':10,'UNKNOWN_STAGE_MARKER':60,'HEADER_FORMATTING':779}:errors.append('empty green coverage')
 actualgreen={}
 with (old/'F-00.3_GREEN_CELL_REGISTRY.jsonl').open() as f:
  for line in f:
   x=json.loads(line)
   if x['category']=='EMPTY_FORMATTED':actualgreen[(x['sheet_id'],x['address'])]=x
 if set(actualgreen)!={(x['sheet_id'],x['address']) for x in empty}:errors.append('empty addresses mismatch')
 f004={}
 with (old/'F-00.4_FORMULA_REGISTRY.jsonl').open() as f:
  for line in f:
   x=json.loads(line);f004[x['cell_id']]=x
 actualcells=[c for r in rules for c in r['applies_to']]
 if len(actualcells)!=6674 or not uids(actualcells) or set(actualcells)!=set(f004):errors.append('formula coverage')
 for r in rules:
  if r['source_cell'] not in f004 or r['source_expression']!=f004[r['source_cell']]['expanded_formula']:errors.append('formula source '+r['formula_id'])
 alladdresses={(p['excel']['sheet']+'!'+p['excel']['address']) for p in params}
 if alladdresses & set(f004):errors.append('formula cell appears as input')
 if any(p['automatic_fill_allowed'] or p['has_formula'] or p['has_default'] or p['default_value'] is not None for p in params):errors.append('unsafe automatic filling or defaults')
 if any(not set(p['calculation_groups']).issubset(rids) for p in params):errors.append('unknown formula ref')
 if any(not set(g['parameter_ids']).issubset(pids) for g in groups):errors.append('unknown parameter group ref')
 assigned=[id for g in groups for id in g['parameter_ids']]
 if not uids(assigned) or set(assigned)!=set(pids):errors.append('group coverage')
 cases={x['id'] for x in load(old/'F-00.7_REFERENCE_TEST_CASES.json')['cases']}
 for r in rules:
  if not set(r['control_scenarios']).issubset(cases):errors.append('rule scenario '+r['formula_id'])
 for m in metrics:
  if m['source_formula_id'] not in rids or m['excel_cell'] not in f004 or not set(m['control_scenarios']).issubset(cases):errors.append('metric reference '+m['metric_id'])
 if policy['formula_cell_count']!=6674:errors.append('formula protection count')
 limits={x['id'] for x in load(old/'F-00_LIMITATIONS_REGISTRY.json')['limitations']}
 if not limits.issubset(manifest['limitations']):errors.append('missing prior limits')
 for ref in manifest['registries'].values():
  if not (d/ref).is_file():errors.append('registry missing '+ref)
 for ref in manifest['provenance']:
  if not (root/ref).is_file():errors.append('provenance missing '+ref)
 source=load(old/'F-00.1_SOURCE_MANIFEST.json')
 for f in source['files']:
  path=root/f['path'];data=path.read_bytes() if path.is_file() else b''
  if len(data)!=f['size_bytes'] or hashlib.sha256(data).hexdigest()!=f['sha256']:errors.append('source mismatch '+f['path'])
 print(json.dumps({'parameters':len(params),'green_populated':len(green),'empty_green':len(empty),'empty_classes':counts,'rules':len(rules),'formula_addresses':len(actualcells),'metrics':len(metrics),'groups':len(groups),'schema_validation':'PASS supported subset; two negative checks','source_files':len(source['files']),'errors':errors},ensure_ascii=False))
 if errors:raise SystemExit(1)
if __name__=='__main__':main()
