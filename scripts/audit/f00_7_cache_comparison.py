#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Run unchanged TS calculation logic from a temporary copy and compare XLSX cached values."""
import argparse,decimal,hashlib,json,pathlib,subprocess,tempfile,zipfile,xml.etree.ElementTree as ET
D=decimal.Decimal;NS={'m':'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
def col(n):
 s=''
 while n:n,r=divmod(n-1,26);s=chr(65+r)+s
 return s
def main():
 ap=argparse.ArgumentParser();ap.add_argument('--root',type=pathlib.Path,default=pathlib.Path('.'));ap.add_argument('--output',type=pathlib.Path,required=True);a=ap.parse_args();root=a.root.resolve();wb=next(root.glob('*.xlsx'));source=root/'app/src/lib/iftpModel.ts';baseline=root/'app/src/data/iftpBaseline.json';x=source.read_text();old="import baseline from '../data/iftpBaseline.json'";new="import baseline from './iftpBaseline.json' with { type: 'json' }";assert x.count(old)==1
 with tempfile.TemporaryDirectory(prefix='kontur_f007_') as tmp:
  tmp=pathlib.Path(tmp);copy=x.replace(old,new,1);(tmp/'iftpModel.ts').write_text(copy);(tmp/'iftpBaseline.json').write_bytes(baseline.read_bytes());assert copy.replace(new,old,1)==x
  run='''import {defaultInputs,calculateIftpModel,validateInputs,annualize} from './iftpModel.ts';
const base=calculateIftpModel(defaultInputs,'base');
const zero=calculateIftpModel({...defaultInputs,startSales:0},'base');
const noCapex=calculateIftpModel({...defaultInputs,capex:defaultInputs.capex.map(x=>({...x,count:0}))},'base');
const july=calculateIftpModel({...defaultInputs,startDate:'2027-07-01'},'base');
console.log(JSON.stringify({inputs:defaultInputs,base,experiments:{zero_sales:{irr:zero.kpis.irr,payback:zero.kpis.payback,revenue_total:zero.revenueGross.reduce((a,b)=>a+b,0),min_cash:Math.min(...zero.cashNoFinancing),max_cash:Math.max(...zero.cashNoFinancing)},zero_capex:{capex_total:noCapex.capex.reduce((a,b)=>a+b,0),financing:noCapex.financingAmount},non_january:{start:july.dates[0],period12:july.dates[11],period13:july.dates[12],annual_labels:annualize(july).map(x=>x.year)},validation:validateInputs(defaultInputs)}}));'''
  (tmp/'run.mjs').write_text(run);result=subprocess.run(['node','--experimental-strip-types',str(tmp/'run.mjs')],text=True,capture_output=True,check=True);ts=json.loads(result.stdout)
 structure=json.loads((root/'docs/audit/F-00.2_WORKBOOK_STRUCTURE.json').read_text());paths={s['name']:s['path'] for s in structure['sheets']};cache={}
 with zipfile.ZipFile(wb,'r') as z:
  for sh,path in paths.items():
   r=ET.fromstring(z.read(path));cache[sh]={}
   for c in r.findall('m:sheetData/m:row/m:c',NS):
    v=c.find('m:v',NS)
    if v is not None and v.text is not None:cache[sh][c.get('r')]={'value':v.text,'type':c.get('t','n'),'formula':c.find('m:f',NS) is not None}
 metrics=[('payroll','ФОТ',8,61,'payroll',1),('opex','Расходы и Выручка',5,31,'expenses',1),('revenue','Расходы и Выручка',5,51,'revenueGross',1),('capex_monthly','Финансирование и Налоги',4,9,'capex',1),('pre_financing','Финансирование и Налоги',4,12,'cashBeforeFinancing',1),('vat','Финансирование и Налоги',4,34,'vatPaid',1),('income_tax','Финансирование и Налоги',4,35,'incomeTax',1),('revenue_net','ОФР + ОДДС',4,9,'revenueNet',1),('profit_before_tax','ОФР + ОДДС',4,13,'pbt',1),('net_profit','ОФР + ОДДС',4,16,'netProfit',1),('cash_flow','ОФР + ОДДС',4,44,'netCash',1),('cumulative_cash','ОФР + ОДДС',4,45,'cashCumulative',1),('cash_without_financing','ОФР + ОДДС',4,46,'cashNoFinancing',1),('cumulative_cash_without_financing','ОФР + ОДДС',4,47,'cashNoFinancingCumulative',1)]
 comps=[]
 def compare(metric,sh,addr,actual,sign=1,period=None):
  ref=cache[sh].get(addr);entry={'metric':metric,'excel_sheet':sh,'excel_address':addr,'period':period,'reference_origin':'XLSX_SAVED_CACHE','reference_value_raw':None if ref is None else ref['value'],'reference_is_formula_cache':None if ref is None else ref['formula'],'typescript_value':actual,'sign_convention_multiplier':sign,'reference_adjusted':None,'absolute_difference':None,'relative_difference':None,'tolerance':None,'tolerance_basis':'Для десятичного XML-представления — половина последней позиции; для целого — только 1e-12 от масштаба; добавлен 1e-12 от масштаба для двоичного представления. Это технический критерий, не финансовый допуск.','status':'REFERENCE_MISSING'}
  if ref and ref['type'] in ('n',None) and ref['value']!='':
   raw=D(ref['value']);adjusted=raw*D(sign);value=D(str(actual));diff=abs(value-adjusted);scale=max(abs(adjusted),D(1));quantum=D(1).scaleb(raw.as_tuple().exponent);tol=(abs(quantum)/2 if raw.as_tuple().exponent<0 else D(0))+scale*D('1e-12');entry.update(reference_adjusted=str(adjusted),absolute_difference=str(diff),relative_difference=str(diff/abs(adjusted)) if adjusted else None,tolerance=str(tol),status='WITHIN_CACHE_PRECISION' if diff<=tol else 'DIFFERENT')
  comps.append(entry)
 for metric,sh,start,row,key,sign in metrics:
  for i,val in enumerate(ts['base'][key]):compare(metric,sh,col(start+i)+str(row),val,sign,i+1)
 compare('initial_capex','Капитальные затраты','F15',ts['base']['capex'][0]);compare('monthly_depreciation','Капитальные затраты','G15',ts['base']['depreciation'][0]);compare('financing_amount','Финансирование и Налоги','D14',ts['base']['financingAmount'],-1)
 for row,key in [(53,'npv'),(54,'irr'),(55,'payback'),(56,'roi'),(57,'pi'),(58,'fcf')]:compare(key,'ОФР + ОДДС','D'+str(row),ts['base']['kpis'][key])
 out={'schema_version':'1.0','source_xlsx':str(wb.relative_to(root)),'source_sha256':hashlib.sha256(wb.read_bytes()).hexdigest(),'node_version':subprocess.check_output(['node','--version'],text=True).strip(),'execution':'Node strip-types; isolated temporary copy; only import path and JSON import attribute changed; original calculation text otherwise byte-identical.','reference_origin':'XLSX_SAVED_CACHE; no Excel recalculation','base_inputs':ts['inputs'],'technical_comparison_note':'Сравнение с округлённым сохранённым кэшем, не проверка эквивалентности Excel. Значения без эталона не подменяются.','summary':{'count':len(comps),'by_status':{status:sum(c['status']==status for c in comps) for status in ('WITHIN_CACHE_PRECISION','DIFFERENT','REFERENCE_MISSING')}},'comparisons':comps,'typescript_only_experiments':ts['experiments']}
 a.output.write_text(json.dumps(out,ensure_ascii=False,indent=2)+'\n')
 print(json.dumps(out['summary'],ensure_ascii=False))
if __name__=='__main__':main()
