#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Read-only structured temporal, OOXML metadata and comments audit."""
import argparse,collections,hashlib,json,posixpath,re,sys,zipfile,xml.etree.ElementTree as ET
from pathlib import Path
M='http://schemas.openxmlformats.org/spreadsheetml/2006/main';R='http://schemas.openxmlformats.org/officeDocument/2006/relationships';ns={'m':M};q=lambda x:'{%s}%s'%(M,x)
def load(p):return json.loads(p.read_text(encoding='utf-8'))
def dump(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2,sort_keys=True)+'\n',encoding='utf-8')
def local(x):return x.rsplit('}',1)[-1]
def coord(s):
 m=re.fullmatch(r'\$?([A-Z]+)\$?(\d+)',s);assert m,s
 c=0
 for v in m.group(1):c=c*26+ord(v)-64
 return int(m.group(2)),c
def inrange(a,rg):
 row,col=coord(a);v=rg.split(':');r1,c1=coord(v[0]);r2,c2=coord(v[-1]);return r1<=row<=r2 and c1<=col<=c2
def main():
 ap=argparse.ArgumentParser();ap.add_argument('xlsx',type=Path);ap.add_argument('prior',type=Path);ap.add_argument('out',type=Path);a=ap.parse_args();a.out.mkdir(parents=True,exist_ok=True)
 structure=load(a.prior/'F-00.2_WORKBOOK_STRUCTURE.json');old=load(a.prior/'F-00.2.1_TIMELINE_REGISTRY.json');bl=load(a.prior/'F-00.2.1_LOGICAL_BLOCKS.json')['blocks'];prevmeta=load(a.prior/'F-00.2.1_METADATA_REGISTRY.json');
 rows=collections.defaultdict(list)
 with (a.prior/'F-00.2_CELL_INVENTORY.jsonl').open(encoding='utf-8') as f:
  for line in f:
   x=json.loads(line)
   if x['has_content']:rows[x['sheet_id']].append(x)
 lookup={(x['sheet_id'],x['cell_address']):x for group in rows.values() for x in group}
 cases={'1':{'monthly':['D9:BK10'],'project_stage':['B11:BK16']},'2':{},'3':{'monthly':['H4:BO5'],'intermediate_total':['H61:BO61']},'4':{'monthly':['E4:BL5'],'intermediate_total':['E31:BL31','E51:BL51']},'5':{'monthly':['D4:BK5'],'intermediate_total':['D12:BK12'],'cumulative':['D17:BK17'],'project_total':['D14']},'6':{'monthly':['D4:BK5'],'intermediate_total':['D16:BK16','D22:BK22','D44:BK44'],'cumulative':['D45:BK45','D47:BK47'],'project_total':['D53:D58']}}
 types=['monthly','quarterly','annual','project_stage','intermediate_total','cumulative','project_total'];matrix=[]
 refpat=re.compile(r'(?<![A-Z0-9_])\$?([A-Z]{1,3})\$?(\d+):\$?([A-Z]{1,3})\$?(\d+)',re.I)
 for sh in structure['sheets']:
  sid=sh['sheet_id'];group=rows[sid];texts=[{'address':c['cell_address'],'text':c['resolved_value']} for c in group if c['normalized_cell_type']=='text'];found=[]
  for c in group:
   if c['formula']:
    refs=[]
    for match in refpat.finditer(c['formula']):
     aa=coord(match[1].upper()+match[2]);bb=coord(match[3].upper()+match[4])
     if aa[0]==bb[0] and abs(aa[1]-bb[1])>=2:refs.append(match.group(0))
    if refs:found.append({'address':c['cell_address'],'formula':c['formula'],'horizontal_ranges':refs,'formula_type':c['formula_type'],'formula_attributes':c['formula_attributes'],'note':'Кандидат для проверки: горизонтальный диапазон сам по себе не доказывает квартальный или годовой итог.'})
  sheetmatrix=[]
  for kind in types:
   ranges=cases[sid].get(kind,[])
   if ranges:status='PRESENT';note='Адреса и формулы являются структурными доказательствами; тип интерпретируется без пересчёта.'
   elif kind=='project_stage' and sid!='1':status='NOT_APPLICABLE';note='Раздел этапов проекта расположен на листе 1; иные листы не являются планом этапов.'
   elif sid=='2' and kind in ('monthly','quarterly','annual','cumulative'):status='NOT_APPLICABLE';note='Лист содержит перечень затрат и срок службы, отдельной шкалы периодов не обнаружено.'
   elif kind in ('quarterly','annual'):status='UNKNOWN';note='Автоматически собраны формулы с горизонтальными диапазонами и подписи; отсутствие скрытой агрегации без заголовков не доказано.'
   else:status='UNKNOWN';note='Структурные признаки исследованы, отсутствие этого представления не доказано.'
   evidence=[]
   for rg in ranges:
    cs=[c for c in group if inrange(c['cell_address'],rg)];fs=[c for c in cs if c['formula_type'] is not None];masters=[c for c in fs if c['formula']];evidence.append({'range':rg,'cells_with_content':len(cs),'formula_count':len(fs),'examples':[{'address':c['cell_address'],'formula':c['formula'],'formula_type':c['formula_type'],'attributes':c['formula_attributes']} for c in masters[:3]],'labels':[{'address':c['cell_address'],'text':c['resolved_value']} for c in cs if c['normalized_cell_type']=='text'][:15]})
   sheetmatrix.append({'type':kind,'status':status,'evidence':evidence,'reason':note})
  matrix.append({'sheet_id':sid,'sheet_name':sh['name'],'search_scope':{'content_range':sh['content_range'],'all_content_cells':len(group),'merged_ranges':sh['merged_ranges'],'text_cells':texts,'formula_count':sum(c['formula_type'] is not None for c in group),'formula_candidates_with_horizontal_ranges':found,'search_limitations':'Shared-зависимые формулы не развёрнуты; косвенные ссылки и альтернативные представления могут не распознаваться.'},'representations':sheetmatrix})
 dump(a.out/'F-00.2.2_TEMPORAL_MATRIX.json',{'schema_version':'1.0','source_sha256':structure['source_sha256'],'sheets':matrix,'verified_monthly_timelines':old['timelines'],'monthly_sequences_equal':old['cross_sheet'],'embedded_temporal_aggregations':[{'sheet_name':'Расходы и Выручка','cells':'E26:BL26','sample_cell':'E26','description':'Условное суммирование продаж по скользящему диапазону с MOD(period,4); это расчёт расхода в месячном столбце, а не отдельная квартальная отчётная шкала.'},{'sheet_name':'Расходы и Выручка','cells':'E28:BL28','sample_cell':'E28','description':'Расход с периодичностью 12 месяцев и суммированием ряда; не отдельная годовая отчётная шкала.'},{'sheet_name':'Финансирование и Налоги','cells':'D37:BK38','sample_cell':'D37','description':'SUMIFS с датами от начала календарного года до текущей даты используется внутри формулы режима налогообложения; это вычисление внутри месячных столбцов, а не отдельный годовой отчёт.'}],'limits':['Вхождение горизонтального диапазона не отличает надёжно итог по времени от иных расчётов.','Квартальные и годовые виды не признаны отсутствующими без достаточных оснований.']})
 with zipfile.ZipFile(a.xlsx) as z:
  parts=set(z.namelist());data=z.read('xl/metadata');printable=re.findall(rb'[\x20-\x7e]{4,}',data); strings=[x.decode('ascii') for x in printable];arrays=[];rns={'r':R,'m':M}
  for sh in structure['sheets']:
   root=ET.fromstring(z.read(sh['path']))
   for c in root.findall('.//m:sheetData/m:row/m:c',ns):
    f=c.find('m:f',ns)
    if f is not None and f.get('t')=='array':arrays.append({'sheet_name':sh['name'],'address':c.get('r'),'formula':f.text,'formula_attributes':dict(f.attrib),'cell_attributes':dict(c.attrib),'cache_present':c.find('m:v',ns) is not None,'cm_vm':{k:c.get(k) for k in ('cm','vm') if c.get(k) is not None}})
  comments=[]
  for sh in structure['sheets']:
   relpath=posixpath.dirname(sh['path'])+'/_rels/'+posixpath.basename(sh['path'])+'.rels'
   if relpath not in parts:continue
   rr=ET.fromstring(z.read(relpath))
   for rel in rr:
    if not rel.get('Type','').endswith('/comments'):continue
    path=posixpath.normpath(posixpath.join(posixpath.dirname(sh['path']),rel.get('Target')));root=ET.fromstring(z.read(path));authors=root.findall('m:authors/m:author',ns)
    for c in root.findall('m:commentList/m:comment',ns):
     addr=c.get('ref');tx=''.join(t.text or '' for t in c.findall('.//m:t',ns));aid=c.get('authorId');matches=[]
     for b in bl:
      if b['sheet_id']==sh['sheet_id'] and any(inrange(addr,rg) for rg in b['cell_ranges']):
       ra=b['cell_ranges'][0].split(':');r1,c1=coord(ra[0]);r2,c2=coord(ra[-1]);matches.append(((r2-r1+1)*(c2-c1+1),b['block_id']))
     low=tx.lower()
     category='инструкция по заполнению' if any(k in low for k in ('заполн','введите','внести','укажите')) else 'описание расчёта' if any(k in low for k in ('расчет','расчёт','рассчит','формул')) else 'методологическое пояснение' if any(k in low for k in ('налог','ставк','амортиз','норматив')) else 'пояснение финансового параметра' if any(k in low for k in ('сумм','цена','месяц','выруч','расход')) else 'UNKNOWN'
     comments.append({'sheet_id':sh['sheet_id'],'sheet_name':sh['name'],'address':addr,'text':tx,'author_present':aid is not None and aid.isdigit() and int(aid)<len(authors) and bool(authors[int(aid)].text),'block_id':min(matches)[1] if matches else None,'category':category,'category_status':'INFERRED' if category!='UNKNOWN' else 'UNKNOWN','potential_significance':'Требуется ручная оценка на F-00.4 и при формировании параметров; не изменяет методологию.','source_part':path})
  comments.sort(key=lambda c:(int(c['sheet_id']),coord(c['address'])));assert len(comments)==33
  dump(a.out/'F-00.2.2_COMMENTS_REGISTRY.json',{'schema_version':'1.0','privacy':'Локальный реестр может содержать персональные и чувствительные сведения; не передавать без проверки.','count':len(comments),'comments':comments})
  signatures={'zip':data.startswith(b'PK\x03\x04'),'gzip':data.startswith(b'\x1f\x8b'),'bzip2':data.startswith(b'BZh'),'xz':data.startswith(b'\xfd7zXZ\x00'),'ole':data.startswith(bytes.fromhex('d0cf11e0a1b11ae1')),'xml':data.lstrip().startswith(b'<'),'zlib_common':len(data)>1 and data[0]==0x78 and (data[0]*256+data[1])%31==0}
  assessment={'schema_version':'1.0','binary_part':{'path':'xl/metadata','size_bytes':len(data),'sha256':hashlib.sha256(data).hexdigest(),'content_type':'application/binary','signature_hex_first_32_bytes':data[:32].hex(),'known_magic_signatures':signatures,'ascii_strings':strings,'interpretation':'Неизвестный двоичный формат; проверка сигнатур не исключает сжатие или вложенные структуры.'},'relations':[x for x in prevmeta['relationships'] if x['destination']=='xl/metadata'],'workbook_extensions':prevmeta['extension_elements'],'cell_metadata_refs':prevmeta['cell_metadata_references'],'array_formulas':arrays,'structural_assessment':{'direct_cm_vm_references':'Не обнаружены в XML ячеек','relationship':'workbook extension GoogleSheetsCustomDataVersion2 -> rId10 -> workbookmetadata -> xl/metadata','named_ranges_count':len(structure['defined_names']),'calc_properties':structure['calculation_properties'],'external_link_parts':[p for p in sorted(parts) if p.startswith('xl/externalLinks/')],'formula_extensions':'На уровне листов ext-элементы не обнаружены; нестандартный двоичный формат не интерпретирован.','shared_and_caches':'Прямых структурных ссылок на metadata в элементах формул и кэша не обнаружено; косвенное влияние неизвестно.','classification':4,'conclusion':'Данных недостаточно для надёжной оценки влияния бинарной части на вычисления.'}}
  dump(a.out/'F-00.2.2_METADATA_ASSESSMENT.json',assessment)
  limit={'id':'LIM-XLSX-001','description':'Неинтерпретированная бинарная часть xl/metadata, связанная с расширением книги Google Sheets.','confirmed':['286 байт, application/binary; rId10 связывает расширение workbook и часть.','У ячеек не найдены cm/vm; три array формулы зафиксированы отдельно.','Ни книга, ни кэш не пересчитывались.'],'unconfirmed':['Не доказано отсутствие вычислительного влияния или возможность безопасного удаления.'],'risks':['Потеря или изменение семантики при импорте, пересчёте или экспорте.'],'affected':['импорт XLSX','расчётный движок','сверка Excel','экспорт/редактирование эталонного шаблона'],'constraints':['Не считать часть безопасной для удаления.','При будущих операциях с эталонным шаблоном, если механизм экспорта предусматривает сохранение части, сохранять её байты и связи без изменения.'],'required_checks':{'F-00.4':'Проверить структуру и зависимости трёх array-формул с учётом метаданных.','F-00.7':'Независимо сопоставить результаты с эталоном и исследовать расхождения.','F-06':'Испытать воспроизводимый движок и операции импорта/экспорта с сохранением части.'},'closure':'Достоверно установить значение компонента или экспериментально и независимо обосновать отсутствие влияния на все применимые сценарии, подтвердить сохранение части и связей.'}
  dump(a.out/'F-00.2.2_LIMITATIONS.json',{'schema_version':'1.0','limitations':[limit]})
if __name__=='__main__':
 try:main()
 except (OSError,ValueError,AssertionError,KeyError,ET.ParseError,zipfile.BadZipFile) as e:print('Ошибка аудита:',type(e).__name__,str(e),file=sys.stderr);sys.exit(1)
