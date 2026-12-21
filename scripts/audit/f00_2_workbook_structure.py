#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Read-only, deterministic OOXML structural inventory; no calculation or network."""
import argparse, collections, hashlib, json, posixpath, re, sys, zipfile
from pathlib import Path
import xml.etree.ElementTree as ET
M='http://schemas.openxmlformats.org/spreadsheetml/2006/main'; R='http://schemas.openxmlformats.org/officeDocument/2006/relationships'; P='http://schemas.openxmlformats.org/package/2006/relationships'
N={'m':M,'r':R}; q=lambda x:'{%s}%s'%(M,x)
def dump(p,v): p.write_text(json.dumps(v,ensure_ascii=False,indent=2,sort_keys=True)+'\n',encoding='utf-8')
def local(t):return t.rsplit('}',1)[-1]
def coord(s):
 m=re.fullmatch(r'\$?([A-Z]+)\$?(\d+)',s); assert m,s
 col=0
 for c in m.group(1):col=col*26+ord(c)-64
 return int(m.group(2)),col
def namecol(n):
 s=''
 while n:n,r=divmod(n-1,26);s=chr(65+r)+s
 return s
def bounds(cells):
 if not cells:return None
 rs,cs=zip(*cells);return f'{namecol(min(cs))}{min(rs)}:{namecol(max(cs))}{max(rs)}'
def rect(ref):
 a,*b=ref.split(':'); x=coord(a);y=coord(b[0]) if b else x;return x[0],x[1],y[0],y[1]
def attrs(e):return None if e is None else {local(k):v for k,v in sorted(e.attrib.items())}
def val(e):return None if e is None else (e.text if e.text is not None else '')
def fmtclass(i,custom):
 if i in (14,15,16,17,18,19,20,21,22,45,46,47):return 'date_time'
 if i in (9,10):return 'percentage'
 if i in (5,6,7,8,41,42,43,44):return 'currency_accounting'
 s=custom.get(i,''); s=re.sub(r'"[^"]*"|\\.|\[[^]]*\]','',s).lower()
 if re.search(r'[ydhs]|m{2,}',s):return 'date_time'
 if '%' in s:return 'percentage'
 if any(x in s for x in ('$','€','₽','£')):return 'currency_accounting'
 return 'other'
def main():
 ap=argparse.ArgumentParser();ap.add_argument('xlsx',type=Path);ap.add_argument('out',type=Path);a=ap.parse_args();a.out.mkdir(parents=True,exist_ok=True)
 digest=hashlib.sha256(a.xlsx.read_bytes()).hexdigest()
 with zipfile.ZipFile(a.xlsx,'r') as z:
  names=set(z.namelist());read=lambda p:ET.fromstring(z.read(p)); parts=[{'path':x.filename,'size':x.file_size,'compressed_size':x.compress_size} for x in sorted(z.infolist(),key=lambda x:x.filename)]
  rels=[]
  for p in sorted(x for x in names if x.endswith('.rels')):
   for e in read(p):
    external=e.get('TargetMode')=='External';rels.append({'part':p,'id':e.get('Id'),'type':e.get('Type'),'target':None if external else e.get('Target'),'target_mode':e.get('TargetMode','Internal')})
  namespaces=set()
  for p in sorted(x for x in names if x.endswith(('.xml','.rels','.vml')) or x=='[Content_Types].xml'):
   try:
    import io
    for _,pair in ET.iterparse(io.BytesIO(z.read(p)),events=['start-ns']):namespaces.add(pair[1])
   except ET.ParseError:pass
  wb=read('xl/workbook.xml'); wr=read('xl/_rels/workbook.xml.rels'); targets={x.get('Id'):x.get('Target') for x in wr}
  st=read('xl/styles.xml');custom={int(e.get('numFmtId')):e.get('formatCode') for e in st.findall('m:numFmts/m:numFmt',N)}
  fills=st.findall('m:fills/m:fill',N);xfs=st.findall('m:cellXfs/m:xf',N)
  styles=[]
  for i,x in enumerate(xfs):
   f=int(x.get('fillId','0')); fill=fills[f];pattern=fill.find('m:patternFill',N)
   styles.append({'style_id':i,'fill_id':f,'font_id':int(x.get('fontId','0')),'border_id':int(x.get('borderId','0')),'num_fmt_id':int(x.get('numFmtId','0')),'fill_pattern':attrs(pattern),'foreground':attrs(pattern.find('m:fgColor',N)) if pattern is not None else None,'background':attrs(pattern.find('m:bgColor',N)) if pattern is not None else None,'count':0,'sheets':{}})
  ss=[]
  if 'xl/sharedStrings.xml' in names:
   ss=[''.join(t.text or '' for t in si.findall('.//m:t',N)) for si in read('xl/sharedStrings.xml').findall('m:si',N)]
  sheets=[]; allrows=[]
  for idx,sh in enumerate(wb.findall('m:sheets/m:sheet',N),1):
   sid=sh.get('sheetId');sn=sh.get('name');target=targets[sh.get('{%s}id'%R)];path=posixpath.normpath(target.lstrip('/') if target.startswith('/') else posixpath.join('xl',target));root=read(path)
   merges=[e.get('ref') for e in root.findall('m:mergeCells/m:mergeCell',N)];mr=[(x,rect(x)) for x in merges]
   hiddenrows={int(x.get('r')) for x in root.findall('m:sheetData/m:row',N) if x.get('hidden') in ('1','true')};hiddenranges=[(int(x.get('min')),int(x.get('max'))) for x in root.findall('m:cols/m:col',N) if x.get('hidden') in ('1','true')]
   counts=collections.Counter(); fc=collections.Counter();cache=collections.Counter();types=collections.Counter(); formats=collections.Counter(); points=[];content=[];fpoints=[];cols=set();headers=[]
   for row in root.findall('m:sheetData/m:row',N):
    for c in row.findall('m:c',N):
     address=c.get('r');ri,ci=coord(address);points.append((ri,ci));cols.add(ci);typ=c.get('t','n');v=c.find('m:v',N);raw=val(v);f=c.find('m:f',N);formula=val(f);inline=c.find('m:is',N)
     resolved=''.join(t.text or '' for t in inline.findall('.//m:t',N)) if inline is not None else (ss[int(raw)] if typ=='s' and raw not in (None,'') else raw)
     has=f is not None or v is not None or inline is not None
     style=int(c.get('s','0')); assert style<len(styles);stl=styles[style];stl['count']+=1;stl['sheets'][sn]=stl['sheets'].get(sn,0)+1
     nf=stl['num_fmt_id']; category=fmtclass(nf,custom);formats[category]+=1
     if f is not None:normalized='formula';fc[f.get('t','normal')]+=1;cache['absent' if v is None or raw=='' else 'present']+=1;cache['error']+=typ=='e' and v is not None and raw!='';fpoints.append((ri,ci))
     elif not has:normalized='empty'
     elif typ in ('s','inlineStr','str'):normalized='text'
     elif typ=='b':normalized='boolean'
     elif typ=='e':normalized='error'
     elif typ=='d':normalized='date_time'
     elif typ=='n':normalized='date_time' if category=='date_time' else 'numeric'
     else:normalized='other'
     types[normalized]+=1;counts['empty_styled']+=not has and 's' in c.attrib;counts['content']+=has
     if has:content.append((ri,ci))
     if typ=='s':counts['shared_strings']+=1
     if typ=='inlineStr':counts['inline_strings']+=1
     if f is None and typ=='n' and v is not None:counts['numeric_constants']+=1
     if ri<=8 and has:headers.append({'address':address,'type':normalized,'raw_value':raw,'resolved_value':resolved if f is None else None,'formula':f is not None})
     merged=next((x for x,(r1,c1,r2,c2) in mr if r1<=ri<=r2 and c1<=ci<=c2),None)
     allrows.append({'sheet_id':sid,'sheet_name':sn,'cell_address':address,'row_index':ri,'column_index':ci,'raw_cell_type':c.get('t'),'normalized_cell_type':normalized,'raw_value':raw,'resolved_value':resolved if f is None else None,'formula':formula,'formula_type':f.get('t','normal') if f is not None else None,'formula_attributes':attrs(f),'cached_value':raw if f is not None else None,'cached_value_type':typ if f is not None and v is not None else None,'style_id':style,'fill_id':stl['fill_id'],'num_fmt_id':nf,'has_content':has,'is_merged':merged is not None,'merged_range':merged,'is_hidden_row':ri in hiddenrows,'is_hidden_column':any(lo<=ci<=hi for lo,hi in hiddenranges)})
   validations=[]
   for x in root.findall('.//m:dataValidation',N):validations.append({'attributes':attrs(x),'formula1':val(x.find('m:formula1',N)),'formula2':val(x.find('m:formula2',N))})
   cf=[]
   for x in root.findall('m:conditionalFormatting',N):cf.append({'sqref':x.get('sqref'),'rules':[attrs(e) for e in x.findall('m:cfRule',N)]})
   links=[{'ref':x.get('ref'),'type':'relationship' if x.get('{%s}id'%R) else 'internal','location_present':x.get('location') is not None} for x in root.findall('m:hyperlinks/m:hyperlink',N)]
   extras={k:[attrs(x) for x in root.findall('m:'+k,N)] for k in ['sheetProtection','protectedRanges','autoFilter','printOptions','pageMargins','pageSetup','headerFooter','sheetPr']}
   sheets.append({'sheet_id':sid,'name':sn,'order':idx,'path':path,'state':sh.get('state','visible'),'dimension':attrs(root.find('m:dimension',N)),'actual_xml_range':bounds(points),'content_range':bounds(content),'formula_range':bounds(fpoints),'represented_rows':len(root.findall('m:sheetData/m:row',N)),'used_columns':len(cols),'xml_cells':len(points),'counts':dict(counts),'types':dict(types),'formats':dict(formats),'formulas':dict(fc),'formula_cache':dict(cache),'hidden_rows':sorted(hiddenrows),'hidden_column_ranges':hiddenranges,'merged_ranges':merges,'panes':[attrs(x) for x in root.findall('m:sheetViews/m:sheetView/m:pane',N)],'validations':validations,'conditional_formatting':cf,'hyperlinks':links,'table_parts':[attrs(x) for x in root.findall('m:tableParts/m:tablePart',N)],'extras':extras,'header_cells':headers})
  meta={'schema_version':'1.0','source_sha256':digest,'source_size':a.xlsx.stat().st_size,'parts':parts,'relationships':rels,'namespaces':sorted(namespaces),'workbook_properties':attrs(wb.find('m:workbookPr',N)),'calculation_properties':attrs(wb.find('m:calcPr',N)),'workbook_protection':attrs(wb.find('m:workbookProtection',N)),'defined_names':[attrs(x) for x in wb.findall('m:definedNames/m:definedName',N)],'shared_string_count':len(ss),'sheets':sheets,'limitations':['Типы дат определены эвристически по numFmt; контекстные и локализованные форматы требуют проверки.','Цвета theme/indexed/tint сохранены в исходном виде, без разрешения в RGB; условное форматирование отдельно от базового стиля.','Пустой элемент v сохранён как пустая строка; для статистики кэша формул считается отсутствующим значением.','Динамические массивы и расширенные правила не декодируются полностью; формулы не вычисляются.','Внешние адреса исключены из реестра связей; их тип сохранён.']}
  registry={'schema_version':'1.0','styles':styles,'fills':[ET.tostring(x,encoding='unicode') for x in fills],'custom_num_formats':custom,'cellStyleXfs_count':len(st.findall('m:cellStyleXfs/m:xf',N)),'cellXfs_count':len(xfs),'font_count':len(st.findall('m:fonts/m:font',N)),'border_count':len(st.findall('m:borders/m:border',N)),'numFmt_count':len(custom),'named_styles':[attrs(x) for x in st.findall('m:cellStyles/m:cellStyle',N)],'dxf_count':len(st.findall('m:dxfs/m:dxf',N))}
  block_defs=[('1','B4:H5','Параметры горизонта и реализации'),('1','B9:BK16','Этапы проекта'),('2','B6:G15','Капитальные затраты и амортизация'),('3','B4:BO14','Административный персонал'),('3','B15:BO45','IT'),('3','B46:BO61','Прочие сотрудники и итог'),('4','B6:BL31','Расходы'),('4','B33:BL51','Выручка'),('5','B7:BK23','Финансирование'),('5','B25:BK38','Налоги'),('5','DZ1:EA5','Списки для проверки данных'),('6','B7:BK16','Отчёт о финансовых результатах'),('6','B18:BK47','Отчёт о движении денежных средств'),('6','B49:BK58','Ключевые показатели')]
  blocks=[]
  for i,(sid,ref,title) in enumerate(block_defs,1):
   r1,c1,r2,c2=rect(ref); subset=[x for x in allrows if x['sheet_id']==sid and r1<=x['row_index']<=r2 and c1<=x['column_index']<=c2 and x['has_content']];labels=[{'address':x['cell_address'],'text':x['resolved_value']} for x in subset if x['normalized_cell_type']=='text' and (x['column_index']<=c1+1 or x['row_index']<=r1+2)]
   blocks.append({'id':f'BLOCK-{i:02}','sheet_id':sid,'sheet_name':next(x['name'] for x in sheets if x['sheet_id']==sid),'range':ref,'name':title,'purpose':title,'confidence':'CONFIRMED' if sid!='5' or ref!='DZ1:EA5' else 'INFERRED','labels':labels,'has_constants':any(x['normalized_cell_type'] in ('numeric','date_time','boolean') for x in subset),'has_formulas':any(x['formula_type'] is not None for x in subset),'total_labels':[x for x in labels if 'итого' in str(x['text']).lower()],'note':'Границы и классификация входных данных предварительные; оформление само по себе не подтверждает разрешение на ввод.'})
  time=[]
  for sh in sheets:
   for rownum in ((9,10) if sh['sheet_id']=='1' else ((4,5) if sh['sheet_id'] in ('3','4','5','6') else ())):
    arr=[x for x in allrows if x['sheet_id']==sh['sheet_id'] and x['row_index']==rownum and x['formula_type'] is not None and x['cached_value'] not in (None,'')]
    if len(arr)>=12:
     time.append({'sheet_id':sh['sheet_id'],'sheet_name':sh['name'],'row':rownum,'range':bounds([(x['row_index'],x['column_index']) for x in arr]),'formula_cells':len(arr),'first_cached':arr[0]['cached_value'],'last_cached':arr[-1]['cached_value'],'interpretation':'INFERRED; проверить тип и заголовки; значения кэша не пересчитаны'})
  meta['time_structure_candidates']=time
  dump(a.out/'F-00.2_LOGICAL_BLOCKS.json',{'schema_version':'1.0','blocks':blocks,'limitations':['Диапазоны блоков приблизительны; статус отражает подписи, а не утверждённые бизнес-требования.']})
  dump(a.out/'F-00.2_WORKBOOK_STRUCTURE.json',meta);dump(a.out/'F-00.2_STYLE_REGISTRY.json',registry)
  with (a.out/'F-00.2_CELL_INVENTORY.jsonl').open('w',encoding='utf-8') as out:
   for row in allrows:out.write(json.dumps(row,ensure_ascii=False,sort_keys=True)+'\n')
if __name__=='__main__':
 try:main()
 except (OSError,ValueError,KeyError,ET.ParseError,zipfile.BadZipFile,AssertionError) as e:print('Ошибка аудита:',type(e).__name__,str(e),file=sys.stderr);sys.exit(1)
