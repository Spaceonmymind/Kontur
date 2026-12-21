#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Reproducible read-only structural refinement of F-00.2."""
import argparse,collections,datetime,hashlib,importlib.util,json,posixpath,re,sys,zipfile,xml.etree.ElementTree as ET
from pathlib import Path

def load(p):return json.loads(p.read_text(encoding='utf-8'))
def dump(p,x):p.write_text(json.dumps(x,ensure_ascii=False,indent=2,sort_keys=True)+'\n',encoding='utf-8')
def local(s):return s.rsplit('}',1)[-1]
def coord(s):
 m=re.fullmatch(r'\$?([A-Z]+)\$?(\d+)',s);assert m,s
 c=0
 for x in m.group(1):c=c*26+ord(x)-64
 return int(m.group(2)),c
def col(n):
 s=''
 while n:n,r=divmod(n-1,26);s=chr(65+r)+s
 return s
def box(s):
 parts=s.split(':');a=coord(parts[0]);b=coord(parts[-1]);return a[0],a[1],b[0],b[1]
def inside(c,b):return b[0]<=c['row_index']<=b[2] and b[1]<=c['column_index']<=b[3]
def runs(cells):
 byrow=collections.defaultdict(list)
 for c in cells:byrow[c['row_index']].append(c['column_index'])
 out=[]
 for row,cols in sorted(byrow.items()):
  vals=sorted(set(cols));start=last=vals[0]
  for n in vals[1:]+[None]:
   if n is not None and n==last+1:last=n;continue
   a=f'{col(start)}{row}';b=f'{col(last)}{row}';out.append(a if a==b else a+':'+b)
   start=last=n
 return out
def main():
 ap=argparse.ArgumentParser();ap.add_argument('xlsx',type=Path);ap.add_argument('prior',type=Path);ap.add_argument('out',type=Path);a=ap.parse_args();a.out.mkdir(parents=True,exist_ok=True)
 prior=load(a.prior/'F-00.2_WORKBOOK_STRUCTURE.json');oldblocks=load(a.prior/'F-00.2_LOGICAL_BLOCKS.json')['blocks'];styles=load(a.prior/'F-00.2_STYLE_REGISTRY.json')
 cells=[];by_sheet=collections.defaultdict(list)
 with (a.prior/'F-00.2_CELL_INVENTORY.jsonl').open(encoding='utf-8') as f:
  for line in f:
   c=json.loads(line)
   if c['has_content']:cells.append(c);by_sheet[c['sheet_id']].append(c)
 assert len(cells)==7793
 # Earlier human-identified blocks; overlapping nested ranges explicitly resolved by smallest area.
 blocks=[]
 for old in oldblocks:
  b=box(old['range']); group=[x for x in by_sheet[old['sheet_id']] if inside(x,b)];labels=[{'cell':x['cell_address'],'text':x['resolved_value']} for x in group if x['normalized_cell_type']=='text' and x['column_index']<=b[1]+1]
  totals=[x for x in group if x['normalized_cell_type']=='text' and isinstance(x['resolved_value'],str) and any(t in x['resolved_value'].lower() for t in ('итого','итог','накопитель','сальдо'))]
  blocks.append({'block_id':old['id'],'parent_block_id':None,'sheet_id':old['sheet_id'],'sheet_name':old['sheet_name'],'block_name':old['name'],'block_type':'section','cell_ranges':[old['range']],'header_cells':old['labels'][:8],'label_cells':labels,'candidate_input_ranges':runs([x for x in group if x['normalized_cell_type'] in ('numeric','date_time','boolean') and x['formula_type'] is None]),'formula_ranges':runs([x for x in group if x['formula_type'] is not None]),'intermediate_total_ranges':runs(totals),'output_ranges':runs([x for x in group if x['row_index'] in {t['row_index'] for t in totals} and x['formula_type'] is not None]), 'evidence':['Подписи и расположение ячеек; границы из F-00.2','Константы являются кандидатами, а не подтверждёнными редактируемыми полями'],'interpretation_status':old['confidence'],'unresolved_questions':['Смысл констант, итоговых значений и точность границ требуют проверки.']})
  assert all(box(r) for r in blocks[-1]['cell_ranges'])
 # Subsections have explicit parents and cannot extend outside their parent.
 childdefs=[('BLOCK-04','B6:BO14','Административный персонал'),('BLOCK-05','B15:BO45','Группа IT'),('BLOCK-06','B46:BO60','Прочие сотрудники'),('BLOCK-07','B8:BL19','Постоянные расходы'),('BLOCK-07','B21:BL28','Переменные расходы'),('BLOCK-08','B35:BL41','Параметры товаров'),('BLOCK-08','B43:BL49','Продажи и выручка по товарам'),('BLOCK-10','B27:BK38','Налоговый режим и налоги'),('BLOCK-13','B20:BK28','Текущие операции'),('BLOCK-13','B30:BK32','Инвестиционные операции'),('BLOCK-13','B34:BK42','Финансовые операции')]
 for i,(parent,ref,title) in enumerate(childdefs,1):
  pb=next(b for b in blocks if b['block_id']==parent); a1=box(ref);p1=box(pb['cell_ranges'][0]);assert p1[0]<=a1[0]<=a1[2]<=p1[2] and p1[1]<=a1[1]<=a1[3]<=p1[3]
  group=[x for x in by_sheet[pb['sheet_id']] if inside(x,a1)];texts=[{'cell':x['cell_address'],'text':x['resolved_value']} for x in group if x['normalized_cell_type']=='text' and x['column_index']<=a1[1]+1]
  blocks.append({'block_id':f'SUB-{i:02}','parent_block_id':parent,'sheet_id':pb['sheet_id'],'sheet_name':pb['sheet_name'],'block_name':title,'block_type':'subsection','cell_ranges':[ref],'header_cells':texts[:3],'label_cells':texts,'candidate_input_ranges':runs([x for x in group if x['formula_type'] is None and x['normalized_cell_type'] in ('numeric','date_time','boolean')]),'formula_ranges':runs([x for x in group if x['formula_type'] is not None]),'intermediate_total_ranges':runs([x for x in group if x['normalized_cell_type']=='text' and 'итого' in str(x['resolved_value']).lower()]),'output_ranges':[],'evidence':['Подписи строк внутри родительского раздела; границы предварительны.'],'interpretation_status':'INFERRED','unresolved_questions':['Точные границы и назначение входов/результатов требуют проверки.']})
 coverage=[];rowmap=[];cnt=collections.Counter();sheet_counts=collections.defaultdict(collections.Counter)
 for sh in prior['sheets']:
  sid=sh['sheet_id'];groups=collections.defaultdict(list)
  for c in by_sheet[sid]:
   matches=[]
   for b in blocks:
    if b['sheet_id']==sid:
     rec=box(b['cell_ranges'][0])
     if inside(c,rec):matches.append(((rec[2]-rec[0]+1)*(rec[3]-rec[1]+1),b['block_id']))
   if matches:status='ASSIGNED_TO_BLOCK';bid=min(matches)[1];reason=None
   elif sid=='1' and c['cell_address']=='B7':status='STRUCTURAL_HEADER';bid=None;reason='Поясняющий текст перед планом этапов.'
   elif sid=='1' and c['cell_address']=='N7':status='SERVICE_CELL';bid=None;reason='Подпись гиперссылки рядом с пояснением.'
   elif c['row_index']<=5:status='STRUCTURAL_HEADER';bid=None;reason='Расположена выше рабочих блоков; заголовок или временная шкала.'
   else:status='UNCLASSIFIED';bid=None;reason='Вне предварительных границ; назначение не установлено.'
   cnt[status]+=1;sheet_counts[sid][status]+=1
   coverage.append({'sheet_id':sid,'sheet_name':sh['name'],'cell_address':c['cell_address'],'status':status,'block_id':bid,'reason':reason})
   groups[c['row_index']].append(c)
  for number,items in sorted(groups.items()):
   rowmap.append({'sheet_id':sid,'sheet_name':sh['name'],'row':number,'text_headers':[{'address':c['cell_address'],'text':c['resolved_value']} for c in items if c['normalized_cell_type']=='text'],'content_ranges':runs(items),'formula_ranges':runs([c for c in items if c['formula_type'] is not None]),'numeric_constants':runs([c for c in items if c['formula_type'] is None and c['normalized_cell_type'] in ('numeric','date_time')]),'merged_ranges':sorted(set(c['merged_range'] for c in items if c['merged_range'])),'candidate_input_ranges':runs([c for c in items if c['formula_type'] is None and c['normalized_cell_type'] in ('numeric','date_time')]),'total_labels':[c['cell_address'] for c in items if c['normalized_cell_type']=='text' and any(t in str(c['resolved_value']).lower() for t in ('итого','итог','накопитель','сальдо'))]})
 result={'schema_version':'1.0','rules':'Основное назначение: наименьший охватывающий блок; вложенные пересечения допустимы; B7 — пояснение, N7 — подпись ссылки; расположенные выше рабочих блоков ячейки — заголовки; прочие — не классифицированы.','counts':dict(cnt),'sheet_counts':{k:dict(v) for k,v in sheet_counts.items()},'cells':coverage}
 dump(a.out/'F-00.2.1_BLOCK_COVERAGE.json',result)
 dump(a.out/'F-00.2.1_LOGICAL_BLOCKS.json',{'schema_version':'1.0','blocks':blocks,'rows':rowmap,'limitations':['Константы — только структурные кандидаты; пользовательский ввод не подтверждён.','Иерархия является неполной; границы блоков предварительные.']})
 # Inspect dates without calculating: saved numeric values only.
 lookup={(c['sheet_id'],c['cell_address']):c for c in cells}; timeline=[]; sequences=[]
 defs=[('1','D9','D10','BK','BLOCK-02'),('3','H4','H5','BO','BLOCK-04'),('4','E4','E5','BL','BLOCK-07'),('5','D4','D5','BK','BLOCK-09'),('6','D4','D5','BK','BLOCK-12')]
 for sid,date_start,num_start,end,bid in defs:
  row,start=coord(date_start);nrow,_=coord(num_start);_,endcol=coord(end+'1'); seq=[];nums=[];details=[]
  for n in range(start,endcol+1):
   d=lookup.get((sid,f'{col(n)}{row}'));p=lookup.get((sid,f'{col(n)}{nrow}'))
   if d is None or p is None:continue
   try:date=(datetime.datetime(1899,12,30)+datetime.timedelta(days=float(d['cached_value'] if d['formula_type'] is not None else d['raw_value']))).date().isoformat()
   except (ValueError,TypeError,OverflowError):date=None
   try:period=int(float(p['cached_value'] if p['formula_type'] is not None else p['raw_value']))
   except (ValueError,TypeError):period=None
   seq.append(date);nums.append(period);details.append({'date_cell':d['cell_address'],'date':date,'date_source':'formula_cache' if d['formula_type'] else 'constant','date_formula':d['formula'],'period_cell':p['cell_address'],'period_number':period,'period_source':'formula_cache' if p['formula_type'] else 'constant','hidden':d['is_hidden_column']})
  sequences.append(seq)
  timeline.append({'timeline_id':'TIME-'+sid,'sheet_name':next(s['name'] for s in prior['sheets'] if s['sheet_id']==sid),'block_id':bid,'header_range':f'{date_start}:{end}{row}','number_range':f'{num_start}:{end}{nrow}','data_ranges':{'1':['D11:BK16'],'3':['H6:BO61'],'4':['E6:BL51'],'5':['D7:BK38'],'6':['D7:BK58']}[sid],'period_type':'MONTH','period_count':len(details),'first_period':seq[0] if seq else None,'last_period':seq[-1] if seq else None,'date_source':'formula cache and/or constant; no recalculation','formula_driven':any(d['date_source']=='formula_cache' for d in details),'hidden_periods':[d['date_cell'] for d in details if d['hidden']],'evidence':details,'interpretation_status':'INFERRED','sequence_period_numbers_valid':nums==list(range(1,61)),'duplicate_dates':len(seq)!=len(set(seq))})
 with zipfile.ZipFile(a.xlsx) as z:
  ns={'m':'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}; names=set(z.namelist());ct=ET.fromstring(z.read('[Content_Types].xml'));defaults={e.get('Extension'):e.get('ContentType') for e in ct if local(e.tag)=='Default'};overrides={e.get('PartName').lstrip('/'):e.get('ContentType') for e in ct if local(e.tag)=='Override'}
  rels=[];missing=[]
  for p in sorted(n for n in names if n.endswith('.rels')):
   base='' if p=='_rels/.rels' else p.split('/_rels/')[0]+'/'+p.split('/_rels/')[1][:-5]
   for e in ET.fromstring(z.read(p)):
    typ=e.get('Type','').rsplit('/',1)[-1];external=e.get('TargetMode')=='External';target=e.get('Target');dest=None if external else posixpath.normpath(target.lstrip('/') if target.startswith('/') else posixpath.join(posixpath.dirname(base),target));present=None if external else dest in names
    if present is False:missing.append({'relationship':p,'id':e.get('Id'),'destination':dest})
    rels.append({'relationship_part':p,'source':base or '/', 'id':e.get('Id'),'type':typ,'external':external,'destination':dest,'destination_exists':present})
  parts=[];extensions=[];references=[];objects=[]
  for p in sorted(names):
   info=z.getinfo(p);content_type=overrides.get(p,defaults.get(p.rsplit('.',1)[-1] if '.' in p else ''));data=z.read(p);root=None;parse='binary'
   if p.endswith(('.xml','.rels','.vml')):
    try:root=ET.fromstring(data);parse='xml'
    except ET.ParseError:parse='invalid_xml'
   namespaces=sorted(set(e.tag[1:].split('}',1)[0] for e in root.iter() if e.tag.startswith('{'))) if root is not None else []
   related=[{'type':r['type'],'destination':r['destination'],'external':r['external']} for r in rels if r['source']==p]
   purpose=('binary workbookmetadata, undocumented format' if p=='xl/metadata' else local(root.tag) if root is not None else 'binary or unknown')
   parts.append({'path':p,'size_bytes':info.file_size,'content_type':content_type,'root_element':local(root.tag) if root is not None else None,'namespaces':namespaces,'outgoing_relationships':related,'interpretation_status':'UNKNOWN' if p=='xl/metadata' else 'CONFIRMED' if root is not None else 'INFERRED','purpose':purpose,'parse':parse})
   if root is not None:
    for e in root.iter():
     if local(e.tag)=='ext':extensions.append({'part':p,'attributes':dict(e.attrib),'child_tags':[local(x.tag) for x in e],'descendants':[{'tag':x.tag,'attribute_names':sorted(x.attrib),'relationship_id':x.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id')} for x in e.iter() if x is not e]})
     if local(e.tag)=='c' and ('cm' in e.attrib or 'vm' in e.attrib):references.append({'part':p,'address':e.get('r'),'cm':e.get('cm'),'vm':e.get('vm')})
    if p.startswith('xl/drawings/drawing') and p.endswith('.xml'):objects.append({'part':p,'kind':'drawing','child_count':len(root),'status':'CONFIRMED' if len(root)==0 else 'PARTIALLY_INTERPRETED'})
    if re.fullmatch(r'xl/comments\d+\.xml',p):objects.append({'part':p,'kind':'comments','count':len(root.findall('.//m:comment',ns)),'cell_refs':[e.get('ref') for e in root.findall('.//m:comment',ns)],'status':'PARTIALLY_INTERPRETED','note':'Тексты и авторы не раскрываются.'})
    if p.endswith('.vml'):objects.append({'part':p,'kind':'vml','element_counts':dict(collections.Counter(local(e.tag) for e in root.iter())),'status':'PARTIALLY_INTERPRETED'})
  metadata={'schema_version':'1.0','parts':parts,'relationships':rels,'missing_internal_targets':missing,'cell_metadata_references':references,'extension_elements':extensions,'objects':objects,'binary_metadata':{'path':'xl/metadata','size_bytes':z.getinfo('xl/metadata').file_size,'content_type':overrides.get('xl/metadata'),'sha256':hashlib.sha256(z.read('xl/metadata')).hexdigest(),'status':'UNKNOWN','note':'Бинарный формат не декодирован; отсутствие cm/vm не доказывает отсутствие влияния на расчёты.'},'limitations':['Внешние адреса не выводятся и не открываются.','VML и текст комментариев содержательно не интерпретированы.','Бинарная часть xl/metadata не является XML и не декодирована.']}
  dump(a.out/'F-00.2.1_METADATA_REGISTRY.json',metadata)
 dump(a.out/'F-00.2.1_TIMELINE_REGISTRY.json',{'schema_version':'1.0','timelines':timeline,'cross_sheet':{'date_sequences_equal':all(q==sequences[0] for q in sequences[1:]),'scope':'Пять указанных шкал; сравнение сохранённых значений','calculated':False},'total_representations':{'monthly':['Расходы и Выручка: строка 31, строка 51; суммы по подписи','ОФР + ОДДС: строки 44–47; по подписи'], 'cumulative':['ОФР + ОДДС: строки 45 и 47'], 'project_totals':['Капитальные затраты: строка 15; ключевые показатели ОФР + ОДДС: строки 49–58'], 'quarter_year':'Встречаются подписи периодичности расходов; наличие отдельного итогового представления не доказано.'},'limitations':['Полная классификация годовых и квартальных итогов не завершена.','Данные кэша могут устареть; пересчёт не выполнялся.']})
if __name__=='__main__':
 try:main()
 except (OSError,ValueError,KeyError,AssertionError,ET.ParseError,zipfile.BadZipFile) as e:print('Ошибка:',type(e).__name__,str(e),file=sys.stderr);sys.exit(1)
