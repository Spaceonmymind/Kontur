#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Conservative, read-only inventory of workbook fills and parameter candidates."""
import argparse,collections,colorsys,hashlib,json,re,sys,zipfile,xml.etree.ElementTree as ET
from pathlib import Path

def load(p):return json.loads(p.read_text(encoding='utf-8'))
def dump(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2,sort_keys=True)+'\n',encoding='utf-8')
def colnum(x):
 c=0
 for a in x:c=c*26+ord(a)-64
 return c
def box(s):
 def cv(x):
  m=re.fullmatch(r'([A-Z]+)(\d+)',x);return int(m[2]),colnum(m[1])
 a=s.split(':');r1,c1=cv(a[0]);r2,c2=cv(a[-1]);return r1,c1,r2,c2
def main():
 ap=argparse.ArgumentParser();ap.add_argument('xlsx',type=Path);ap.add_argument('prior',type=Path);ap.add_argument('out',type=Path);a=ap.parse_args();a.out.mkdir(parents=True,exist_ok=True)
 structure=load(a.prior/'F-00.2_WORKBOOK_STRUCTURE.json');styles=load(a.prior/'F-00.2_STYLE_REGISTRY.json')['styles'];blocks=load(a.prior/'F-00.2.1_LOGICAL_BLOCKS.json')['blocks'];comments=load(a.prior/'F-00.2.2_COMMENTS_REGISTRY.json')['comments'];timelines=load(a.prior/'F-00.2.1_TIMELINE_REGISTRY.json')['timelines'];
 assert hashlib.sha256(a.xlsx.read_bytes()).hexdigest()==structure['source_sha256']
 with zipfile.ZipFile(a.xlsx) as z:
  root=ET.fromstring(z.read('xl/theme/theme1.xml'));ns={'a':'http://schemas.openxmlformats.org/drawingml/2006/main'};scheme=root.find('.//a:clrScheme',ns);theme={}
  for i,name in enumerate(['lt1','dk1','lt2','dk2','accent1','accent2','accent3','accent4','accent5','accent6','hlink','folHlink']):
   node=scheme.find('a:'+name,ns);child=list(node)[0] if node is not None and len(node) else None
   theme[str(i)]=(child.get('val') if child is not None and child.tag.endswith('srgbClr') else child.get('lastClr') if child is not None else None)
 # Indexed colors are not used in the existing cellXfs; preserve without inventing a palette.
 fill_info={}
 for st in styles:
  color=st['foreground'];rgb=None;reason=None
  if color and st['fill_pattern'] and st['fill_pattern'].get('patternType')=='solid':
   if 'rgb' in color:rgb=color['rgb'][-6:].upper()
   elif 'theme' in color:rgb=theme.get(color['theme']);reason='theme'
   elif 'indexed' in color:reason='indexed color not resolved'
   elif 'auto' in color:reason='automatic color not resolved'
   if rgb and color.get('tint'):
    r,g,b=[int(rgb[i:i+2],16)/255 for i in (0,2,4)];h,l,s=colorsys.rgb_to_hls(r,g,b);t=float(color['tint']);l=l*(1+t) if t<0 else l*(1-t)+t;rgb=''.join(f'{round(x*255):02X}' for x in colorsys.hls_to_rgb(h,max(0,min(1,l)),s))
  green=False
  if rgb:
   r,g,b=[int(rgb[i:i+2],16) for i in (0,2,4)];green=g>r and g>=b and g-r>=4
  fill_info[st['style_id']]={'style_id':st['style_id'],'fill_id':st['fill_id'],'pattern':st['fill_pattern'],'raw_foreground':color,'raw_background':st['background'],'resolved_rgb':rgb,'green':green,'resolution_note':reason,'used_cells':st['count']}
 # Two passes, keeping only content rows and selected green rows, not the full inventory.
 byrow=collections.defaultdict(list);green=[];numeric=[];allcounts=collections.Counter();comments_by={(c['sheet_id'],c['address']):c for c in comments}
 with (a.prior/'F-00.2_CELL_INVENTORY.jsonl').open(encoding='utf-8') as f:
  for line in f:
   c=json.loads(line);allcounts['xml_cells']+=1
   if c['has_content'] and c['normalized_cell_type']=='text':byrow[(c['sheet_id'],c['row_index'])].append(c)
   if fill_info[c['style_id']]['green']:green.append(c)
   elif c['formula_type'] is None and c['has_content'] and c['normalized_cell_type'] in ('numeric','date_time','boolean'):numeric.append(c)
 validations={}
 for sh in structure['sheets']:
  for v in sh['validations']:
   for ref in v['attributes'].get('sqref','').split():validations[(sh['sheet_id'],ref)]=v
 def block_for(c):
  matches=[]
  for b in blocks:
   if b['sheet_id']!=c['sheet_id']:continue
   for rg in b['cell_ranges']:
    r1,c1,r2,c2=box(rg)
    if r1<=c['row_index']<=r2 and c1<=c['column_index']<=c2:matches.append(((r2-r1+1)*(c2-c1+1),b['block_id']))
  return min(matches)[1] if matches else None
 def valfor(c):
  for (sid,rg),v in validations.items():
   if sid==c['sheet_id']:
    r1,c1,r2,c2=box(rg.replace('$',''))
    if r1<=c['row_index']<=r2 and c1<=c['column_index']<=c2:return v
  return None
 def cat(c):
  if c['formula_type'] is not None:return 'FORMULA_PROTECTED'
  if not c['has_content']:return 'EMPTY_FORMATTED'
  if c['normalized_cell_type'] in ('numeric','date_time','boolean') or valfor(c):return 'INPUT_CANDIDATE'
  if c['normalized_cell_type']=='text':return 'STRUCTURAL_LABEL'
  return 'UNKNOWN'
 timeline_index={}
 for t in timelines:
  for e in t.get('evidence',[]):
   col=re.match(r'[A-Z]+',e['date_cell']).group();timeline_index[(next(sh['sheet_id'] for sh in structure['sheets'] if sh['name']==t['sheet_name']),col)]={'period_number':e['period_number'],'cached_date':e['date'],'source':'F-00.2.1; кэш, не пересчёт'}
 def parameter(c,origin):
  left=[x for x in byrow.get((c['sheet_id'],c['row_index']),[]) if x['column_index']<c['column_index']];label=max(left,key=lambda x:x['column_index']) if left else None
  comment=comments_by.get((c['sheet_id'],c['cell_address']));val=valfor(c);block=block_for(c)
  col=re.match(r'[A-Z]+',c['cell_address']).group(); known={("1","H4"):("Горизонт планирования","месяц"),("1","H5"):("Месяц реализации","месяц"),("5","D27"):("Режим налогообложения",None),("5","D28"):("НДС с вычетом",None),("6","D51"):("Ставка дисконтирования",None)}.get((c['sheet_id'],c['cell_address'])); temporal=timeline_index.get((c['sheet_id'],col)) if c['row_index']>=6 and not (c['sheet_id']=='5' and c['cell_address'] in ('D27','D28')) else None
  return {'parameter_id':'P-'+c['sheet_id']+'-'+c['cell_address'],'sheet_id':c['sheet_id'],'sheet_name':c['sheet_name'],'cell_address':c['cell_address'],'logical_block_id':block,'parameter_name':known[0] if known else label['resolved_value'] if label else None,'name_evidence':label['cell_address'] if label else None,'original_value':c['resolved_value'],'raw_value':c['raw_value'],'data_type':c['normalized_cell_type'],'unit':known[1] if known else None,'temporal_context':temporal,'style_id':c['style_id'],'fill_id':c['fill_id'],'color':fill_info[c['style_id']],'has_formula':False,'comment':comment['text'] if comment else None,'related_comment_evidence':[{'address':v['address'],'text':v['text'],'relationship':'same column, adjacent row; relevance unconfirmed'} for v in comments if v['sheet_id']==c['sheet_id'] and re.match(r'[A-Z]+',v['address']).group()==re.match(r'[A-Z]+',c['cell_address']).group() and abs(int(re.search(r'\d+',v['address']).group())-c['row_index'])==1],'validation':val,'potential_sources':['USER_INPUT'] if known and c['cell_address'] in ('H4','H5','D27','D28') else ['EXPERT_ASSUMPTION'] if known and c['cell_address']=='D51' else ['UNKNOWN'],'filling_mode':'USER_ONLY' if known and c['cell_address'] in ('H4','H5','D27','D28') else 'EXPERT_REVIEW' if known else 'UNKNOWN','interpretation_status':'INFERRED' if known else 'UNKNOWN','reason':'Предварительная интерпретация по подписи и расположению; автоматическое заполнение не разрешено.' if known else 'Структурный кандидат; смысл, единица, источник и разрешение заполнения не подтверждены. Ближайшая подпись только ориентир.','candidate_origin':origin}
 params=[];counts=collections.Counter();by_sheet=collections.defaultdict(collections.Counter);by_style=collections.Counter();by_block=collections.Counter()
 with (a.out/'F-00.3_GREEN_CELL_REGISTRY.jsonl').open('w',encoding='utf-8') as out:
  for c in green:
   category=cat(c);block=block_for(c);counts[category]+=1;by_sheet[c['sheet_name']][category]+=1;by_style[str(c['style_id'])]+=1;by_block[block or 'UNASSIGNED']+=1
   record={'sheet_id':c['sheet_id'],'sheet_name':c['sheet_name'],'address':c['cell_address'],'block_id':block,'category':category,'reason':{'FORMULA_PROTECTED':'Формула защищена независимо от цвета.','EMPTY_FORMATTED':'В XML нет содержимого.','INPUT_CANDIDATE':'Константа либо ячейка списка валидации; назначение подлежит подтверждению.','STRUCTURAL_LABEL':'Текст без обнаруженной валидации; используется как подпись.','UNKNOWN':'Тип не позволяет определить назначение.'}[category],'has_content':c['has_content'],'formula_type':c['formula_type'],'style_id':c['style_id'],'fill_id':c['fill_id'],'color':fill_info[c['style_id']],'parameter_id':'P-'+c['sheet_id']+'-'+c['cell_address'] if category=='INPUT_CANDIDATE' else None}
   out.write(json.dumps(record,ensure_ascii=False,sort_keys=True)+'\n')
   if category=='INPUT_CANDIDATE':params.append(parameter(c,'green'))
 for c in numeric:params.append(parameter(c,'non_green'))
 params.sort(key=lambda c:(int(c['sheet_id']),int(re.search(r'\d+',c['cell_address']).group()),colnum(re.match(r'[A-Z]+',c['cell_address']).group())))
 groups={}
 for p in params:
  col=re.match(r'[A-Z]+',p['cell_address']).group();row=int(re.search(r'\d+',p['cell_address']).group());monthly=p['sheet_id']=='3' and colnum(col)>=8 and any('фактическое кол-во сотрудников' in str(x['resolved_value']).lower() for x in byrow.get(('3',row),[])); key=(p['sheet_id'],p['logical_block_id'] or 'UNASSIGNED',('ROW-'+str(row)) if monthly else ('COL-'+col),p['candidate_origin']);groups.setdefault(key,[]).append(p['parameter_id'])
 outgroups=[{'group_id':'G-'+str(i+1).zfill(4),'sheet_id':key[0],'logical_block_id':key[1] if key[1]!='UNASSIGNED' else None,'axis':key[2],'origin':key[3],'parameter_ids':ids,'group_kind':'MONTHLY_STAFF_ROW' if key[2].startswith('ROW-') and len(ids)>1 else 'STRUCTURAL_CANDIDATE','semantic_status':'INFERRED' if key[2].startswith('ROW-') and len(ids)>1 else 'UNKNOWN','evidence':'Общий ряд: подпись фактического количества сотрудников в периоде и месячная шкала.' if key[2].startswith('ROW-') and len(ids)>1 else 'Общий лист, блок и столбец; экономическое единство не доказано.'} for i,(key,ids) in enumerate(sorted(groups.items()))]
 # Groups are structural review bundles only; not asserted to be semantic equivalence.
 summary={'green_cells':len(green),'green_categories':dict(counts),'green_by_sheet':{k:dict(v) for k,v in by_sheet.items()},'green_by_style':dict(by_style),'green_by_block':dict(by_block),'parameter_count':len(params),'candidate_origins':dict(collections.Counter(p['candidate_origin'] for p in params)),'sources':dict(collections.Counter(s for p in params for s in p['potential_sources'])),'filling_modes':dict(collections.Counter(p['filling_mode'] for p in params)),'groups':len(outgroups),'source_inventory_cells':allcounts['xml_cells']}
 dump(a.out/'F-00.3_PARAMETER_REGISTRY.json',{'schema_version':'1.0','source_sha256':structure['source_sha256'],'summary':summary,'used_styles':[x for x in fill_info.values() if x['used_cells']],'color_rule':'solid, resolved RGB: G > R and G >= B, G-R >= 4; structural classification only','parameters':params,'limitations':['Подписи ближайшей строки являются кандидатами, а не утверждёнными именами.','Для неизвестного назначения автоматически разрешение на заполнение не предоставляется.','Indexed/automatic цвета не разрешаются; не использованы в применённых стилях книги.']})
 dump(a.out/'F-00.3_PARAMETER_GROUPS.json',{'schema_version':'1.0','groups':outgroups,'limitations':['Структурные группы требуют семантического подтверждения; автоматически агентов не назначают.']})
if __name__=='__main__':
 try:main()
 except (OSError,ValueError,KeyError,AssertionError,ET.ParseError,zipfile.BadZipFile) as e:print('Ошибка:',type(e).__name__,str(e),file=sys.stderr);sys.exit(1)
