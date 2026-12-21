#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Read-only formula inventory and conservative address dependency analysis."""
import argparse,collections,hashlib,json,re,sys
from pathlib import Path
from openpyxl.formula.translate import Translator,TranslatorError
from openpyxl.formula.tokenizer import Tokenizer,TokenizerError
from openpyxl.utils.cell import range_boundaries, get_column_letter

def load(p):return json.loads(p.read_text(encoding='utf-8'))
def dump(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2,sort_keys=True)+'\n',encoding='utf-8')
def node(s,a):return s+'!'+a.replace('$','')
def refparse(v,current,sheets):
 if '[' in v or ']' in v:return None,'external_or_structured'
 if '!' in v:
  sh,addr=v.rsplit('!',1);sh=sh.strip("'").replace("''", "'")
 else:sh,addr=current,v
 if sh not in sheets:return None,'unknown_sheet_or_name'
 if not re.fullmatch(r'\$?[A-Za-z]{1,3}\$?\d+(?::\$?[A-Za-z]{1,3}\$?\d+)?',addr):return None,'name_dynamic_or_unsupported_range'
 try:
  c1,r1,c2,r2=range_boundaries(addr.replace('$',''))
  if c1<1 or r1<1 or c2>16384 or r2>1048576:return None,'out_of_bounds'
  return (sh,c1,r1,c2,r2),None
 except (ValueError,TypeError):return None,'invalid_range'
def cycles(adj):
 # Tarjan: adjacency is formula -> direct formula precedents.
 sys.setrecursionlimit(100000);index=0;inds={};low={};stack=[];on=set();result=[]
 def visit(v):
  nonlocal index
  inds[v]=low[v]=index;index+=1;stack.append(v);on.add(v)
  for w in adj.get(v,()):
   if w not in inds:visit(w);low[v]=min(low[v],low[w])
   elif w in on:low[v]=min(low[v],inds[w])
  if low[v]==inds[v]:
   s=[]
   while True:
    w=stack.pop();on.remove(w);s.append(w)
    if w==v:break
   if len(s)>1 or v in adj.get(v,()):result.append(sorted(s))
 for v in sorted(adj):
  if v not in inds:visit(v)
 return sorted(result)
def main():
 ap=argparse.ArgumentParser();ap.add_argument('xlsx',type=Path);ap.add_argument('prior',type=Path);ap.add_argument('out',type=Path);a=ap.parse_args();a.out.mkdir(parents=True,exist_ok=True)
 st=load(a.prior/'F-00.2_WORKBOOK_STRUCTURE.json');params=load(a.prior/'F-00.3_PARAMETER_REGISTRY.json')['parameters'];blocks=load(a.prior/'F-00.2.1_LOGICAL_BLOCKS.json')['blocks'];assert hashlib.sha256(a.xlsx.read_bytes()).hexdigest()==st['source_sha256'];sheets={s['name'] for s in st['sheets']}
 data=[];formulas=[];masters={};sheetcells=collections.defaultdict(list);cellby={}
 with (a.prior/'F-00.2_CELL_INVENTORY.jsonl').open(encoding='utf-8') as f:
  for line in f:
   c=json.loads(line)
   if not c['has_content']:continue
   nid=node(c['sheet_name'],c['cell_address']);data.append(nid);sheetcells[c['sheet_name']].append((c['row_index'],c['column_index'],nid));cellby[nid]=c
   if c['formula_type'] is not None:
    formulas.append(c)
    if c['formula_type']=='shared' and c['formula']:
     key=(c['sheet_id'],c['formula_attributes']['si']);assert key not in masters;masters[key]=c
 assert len(formulas)==6674
 fids={node(c['sheet_name'],c['cell_address']) for c in formulas};ranges={};edges=collections.defaultdict(set);functions=collections.Counter();ops=collections.Counter();issues=[];kinds=collections.Counter();registry=[]
 for c in formulas:
  nid=node(c['sheet_name'],c['cell_address']);kind=c['formula_type'];kinds[kind]+=1;expr=c['formula'];origin=None
  if kind=='shared' and not expr:
   master=masters.get((c['sheet_id'],c['formula_attributes'].get('si')))
   if not master:issues.append({'cell':nid,'type':'missing_shared_master'});expr=None
   else:
    origin=master['cell_address']
    try:expr=Translator('='+master['formula'],origin=origin).translate_formula(c['cell_address'])[1:]
    except (TranslatorError,ValueError) as e:issues.append({'cell':nid,'type':'translation_failure','detail':str(e)});expr=None
  elif kind=='shared':origin=c['cell_address']
  refs=[];fun=[];constants=[];operators=[];unknown=[]
  if expr is not None:
   try:
    tokens=Tokenizer('='+expr).items
    for token in tokens:
     if token.type=='FUNC' and token.subtype=='OPEN':
      name=token.value[:-1]
      if ':' in name:
       prefix,name=name.rsplit(':',1);unknown.append({'type':'dynamic_range_operator','token':token.value});issues.append({'cell':nid,'type':'dynamic_range_operator','token':token.value});parsed,err=refparse(prefix,c['sheet_name'],sheets)
       if parsed:refs.append({'token':prefix,'parsed':parsed,'kind':'partial_dynamic_prefix'})
      name=name.upper();functions[name]+=1;fun.append(name)
     elif token.type=='OPERAND' and token.subtype=='RANGE':
      parsed,err=refparse(token.value,c['sheet_name'],sheets)
      if err:unknown.append({'type':err,'token':token.value});issues.append({'cell':nid,'type':err,'token':token.value})
      else:refs.append({'token':token.value,'parsed':parsed,'kind':'reference'})
     elif token.type.startswith('OPERATOR'):
      ops[token.value]+=1;operators.append(token.value)
     elif token.type=='OPERAND' and token.subtype in ('NUMBER','TEXT','LOGICAL','ERROR'):constants.append({'type':token.subtype,'value':token.value})
   except (TokenizerError,ValueError,IndexError) as e:unknown.append({'type':'tokenizer_failure','detail':str(e)});issues.append({'cell':nid,'type':'tokenizer_failure','detail':str(e)})
  compact=[]
  for ref in refs:
   sh,c1,r1,c2,r2=ref['parsed'];address=get_column_letter(c1)+str(r1)+(':'+get_column_letter(c2)+str(r2) if c1!=c2 or r1!=r2 else '');rid=node(sh,address);compact.append({'token':ref['token'],'sheet':sh,'address':address,'kind':ref['kind']})
   if c1==c2 and r1==r2:edges[nid].add(rid)
   else:
    if rid not in ranges:ranges[rid]={'id':rid,'sheet':sh,'address':address,'bounds':[c1,r1,c2,r2],'members':sorted(cn for r,cl,cn in sheetcells[sh] if r1<=r<=r2 and c1<=cl<=c2),'note':'Члены — только ячейки с содержимым; пустые адреса сохранены диапазоном.'}
    edges[nid].add(rid)
  registry.append({'cell_id':nid,'sheet_id':c['sheet_id'],'address':c['cell_address'],'formula_type':kind,'raw_formula':c['formula'],'expanded_formula':expr,'shared_master':origin,'formula_attributes':c['formula_attributes'],'references':compact,'functions':sorted(set(fun)),'operators':operators,'constants':constants,'unknown_constructions':unknown,'cache_present':c['cached_value'] not in (None,''),'cached_value_type':c['cached_value_type']})
 adjacency={};reverse=collections.defaultdict(set)
 for f in sorted(fids):
  expanded=set()
  for ref in edges[f]:expanded.update(ranges[ref]['members'] if ref in ranges else [ref])
  adjacency[f]=sorted(n for n in expanded if n in fids)
  for n in expanded:reverse[n].add(f)
 cyc=cycles(adjacency)
 # Reachability from key metrics, conservatively including all static branches and range members.
 outputs=['ОФР + ОДДС!D53','ОФР + ОДДС!D54','ОФР + ОДДС!D55','ОФР + ОДДС!D56','ОФР + ОДДС!D57','ОФР + ОДДС!D58','Финансирование и Налоги!D14'];upstream={};path_index={}
 for target in outputs:
  seen=set();todo=[target]
  while todo:
   v=todo.pop()
   if v in seen:continue
   seen.add(v)
   for ref in edges.get(v,()):
    todo.extend(ranges[ref]['members'] if ref in ranges else [ref])
  upstream[target]=seen
  path_index[target]={'reachable_content_or_references':len(seen),'reachable_formulas':len(seen&fids),'candidate_parameters':[p['parameter_id'] for p in params if node(p['sheet_name'],p['cell_address']) in seen],'note':'Статическое достижение по всем ветвям; диапазоны могут включать неиспользуемые ячейки; без динамических границ неполно.'}
 param_map=[]
 for p in params:
  nid=node(p['sheet_name'],p['cell_address']);hit=[o for o in outputs if nid in upstream[o]]
  param_map.append({'parameter_id':p['parameter_id'],'cell_id':nid,'outputs_reached':hit,'classification':'STATIC_PATH_TO_SELECTED_OUTPUT' if hit else 'NOT_REACHED_OR_UNKNOWN','warning':'Достижение не доказывает фактического влияния при всех входах; отсутствие не доказывает неиспользование; вход/выход не подтверждён.'})
 inter=collections.Counter()
 for f,rs in edges.items():
  sf=f.rsplit('!',1)[0]
  for r in rs:
   sr=r.rsplit('!',1)[0]
   if sf!=sr:inter[(sf,sr)]+=1
 param_nodes={node(p['sheet_name'],p['cell_address']) for p in params}
 content_nodes=[{'id':nid,'kind':'FORMULA' if nid in fids else 'PARAMETER_CANDIDATE' if nid in param_nodes else 'CONSTANT','value_type':cellby[nid]['normalized_cell_type'],'referenced_by_formula':bool(reverse[nid]),'note':'Константа не обязательно является исходным параметром.'} for nid in sorted(data)]
 other_constants=[{'cell_id':nid,'value_type':cellby[nid]['normalized_cell_type'],'status':'UNKNOWN','note':'Константа участвует в статической зависимости, но не является кандидатом F-00.3; назначение не установлено.'} for nid in sorted(data) if nid not in fids and nid not in param_nodes and reverse[nid]]
 graph={'schema_version':'1.0','source_sha256':st['source_sha256'],'edge_direction':'formula -> precedent','content_nodes':content_nodes,'other_referenced_constants':other_constants,'ranges':sorted(ranges.values(),key=lambda x:x['id']),'formula_edges':[{'formula':f,'precedents':sorted(edges[f])} for f in sorted(fids)],'formula_cycles':cyc,'cross_sheet_reference_counts':[{'formula_sheet':x,'precedent_sheet':y,'count':n} for (x,y),n in sorted(inter.items())],'outputs':path_index,'parameter_mapping':param_map,'potentially_unreached_formula_cells':sorted(fids-set().union(*upstream.values())),'warnings':['Статические зависимости включают все ветви IF и все содержательные ячейки диапазонов, что может создавать ложные циклы.','Пустые ячейки диапазона не перечислены как члены; диапазон сохранён символьно.','Динамическая граница D12:INDEX не развёрнута; представление является частичным, не доказательством отсутствия других связей.','Недостижимость относится лишь к выбранным D53:D58 и D14, а не ко всем возможным выходам.']}
 with (a.out/'F-00.4_FORMULA_REGISTRY.jsonl').open('w',encoding='utf-8') as out:
  for r in registry:out.write(json.dumps(r,ensure_ascii=False,sort_keys=True)+'\n')
 dump(a.out/'F-00.4_DEPENDENCY_GRAPH.json',graph)
 dump(a.out/'F-00.4_FUNCTION_COVERAGE.json',{'schema_version':'1.0','functions':dict(sorted(functions.items())),'operators':dict(sorted(ops.items())),'unknown_constructions':issues,'formula_types':dict(kinds),'shared_masters':len(masters),'formula_cells':len(registry),'limitations':['Каталог по токенам; динамический оператор D12:INDEX распознан отдельно, полный Excel-парсер не реализован.','Наличие функции не означает поддержку её вычисления в KONTUR.']})
 # Representative evidence only; semantics are based on explicit labels and no financial correctness is implied.
 samples={'план проекта':[('План проекта','E9'),('План проекта','E10')],'капитальные затраты':[('Капитальные затраты','F7'),('Капитальные затраты','F15')],'фонд оплаты труда':[('ФОТ','H9'),('ФОТ','H61')],'операционные расходы':[('Расходы и Выручка','E18'),('Расходы и Выручка','E26'),('Расходы и Выручка','E28'),('Расходы и Выручка','E31')],'выручка':[('Расходы и Выручка','E43'),('Расходы и Выручка','E51')],'финансирование':[('Финансирование и Налоги','D12'),('Финансирование и Налоги','D14'),('Финансирование и Налоги','D17')],'налоги':[('Финансирование и Налоги','D37'),('Финансирование и Налоги','D38')],'ОФР':[('ОФР + ОДДС','D16')],'ОДДС':[('ОФР + ОДДС','D44'),('ОФР + ОДДС','D45'),('ОФР + ОДДС','D47')],'инвестиционные показатели':[('ОФР + ОДДС',f'D{x}') for x in range(53,59)]}
 byid={r['cell_id']:r for r in registry};sections=[]
 for name,items in samples.items():sections.append({'subsystem':name,'evidence':[{'cell_id':node(sh,addr),'formula':byid[node(sh,addr)]['expanded_formula']} for sh,addr in items if node(sh,addr) in byid],'interpretation_status':'INFERRED','note':'Название по подписи и расположению; методологическая корректность не проверялась.'})
 dump(a.out/'F-00.4_FINANCIAL_LOGIC.json',{'schema_version':'1.0','subsystems':sections,'inter_sheet_references':graph['cross_sheet_reference_counts'],'selected_output_reachability':path_index,'temporal_observations':[{'type':'monthly','evidence':['План проекта!E9','План проекта!E10']},{'type':'periodic','evidence':['Расходы и Выручка!E18','Расходы и Выручка!E26','Расходы и Выручка!E28']},{'type':'year_to_date','evidence':['Финансирование и Налоги!D37','Финансирование и Налоги!D38']},{'type':'cumulative','evidence':['Финансирование и Налоги!D17','ОФР + ОДДС!D45','ОФР + ОДДС!D47']},{'type':'horizon','evidence':['Финансирование и Налоги!D14','ОФР + ОДДС!D53','ОФР + ОДДС!D54','ОФР + ОДДС!D55','ОФР + ОДДС!D56','ОФР + ОДДС!D57','ОФР + ОДДС!D58']}], 'limitations':['LIM-XLSX-001 остаётся открытым: бинарные метаданные не интерпретированы.','LIM-XLSX-002: временные конструкции выделены, но динамические зависимости и полная семантическая классификация не доказаны.']})
 print(json.dumps({'formula_cells':len(registry),'types':dict(kinds),'masters':len(masters),'ranges':len(ranges),'functions':dict(functions),'unknown':len(issues),'cycles':len(cyc),'outputs':{k:len(v['candidate_parameters']) for k,v in path_index.items()},'candidates':len(params),'graph_edges':sum(len(v) for v in edges.values())},ensure_ascii=False))
if __name__=='__main__':
 try:main()
 except (OSError,ValueError,KeyError,AssertionError) as e:print('Ошибка аудита:',type(e).__name__,str(e),file=sys.stderr);sys.exit(1)
