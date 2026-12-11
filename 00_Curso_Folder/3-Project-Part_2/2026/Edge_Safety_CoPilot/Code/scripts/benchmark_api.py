from pathlib import Path
import json,time,threading,urllib.request,urllib.error,datetime,statistics,subprocess,os
import argparse
parser=argparse.ArgumentParser(description='Benchmark integrado do Edge Safety Co-Pilot')
parser.add_argument('--out',required=True,type=Path)
parser.add_argument('--base-url',default='http://127.0.0.1:5000')
args=parser.parse_args()
out=args.out
out.mkdir(parents=True,exist_ok=False)
BASE=args.base_url.rstrip('/')
def http(path, body=None, timeout=10, method=None):
 data=json.dumps(body).encode() if body is not None else None
 req=urllib.request.Request(BASE+path,data=data,method=method or ('POST' if data else 'GET'),headers={'Content-Type':'application/json'} if data else {})
 try:
  with urllib.request.urlopen(req,timeout=timeout) as p:return p.status,json.load(p)
 except urllib.error.HTTPError as e:return e.code,json.loads(e.read())
def append(name,row):
 with (out/name).open('a') as f: f.write(json.dumps(row,ensure_ascii=False)+'\n')
def now():return datetime.datetime.now(datetime.timezone.utc).isoformat()
stop=threading.Event()
def monitor():
 while not stop.is_set():
  try:
   _,s=http('/api/status')
   t=s.get('telemetry',{});m=s.get('metrics',{})
   append('telemetry_monitor.jsonl',{'utc':now(),'telemetry':t,'tags':s.get('tags'),'diag':s.get('diag'),'reactive_mode':s.get('reactive_mode'),'manual_override_remaining_sec':s.get('manual_override_remaining_sec'),'slm_busy':s.get('slm_busy'),'polls':m.get('total_sensor_polls'),'resources':m.get('system_resources')})
  except Exception as e:append('telemetry_monitor.jsonl',{'utc':now(),'error':str(e)})
  stop.wait(2)
def resources():
 while not stop.is_set():
  try:
   ps=subprocess.check_output(['ps','-eo','pid,comm,rss,pcpu,args'],text=True)
   rows=[x.strip() for x in ps.splitlines() if 'llama-server' in x and 'ps -eo' not in x and '/build/bin/llama-server' in x]
   temps={}
   for p in Path('/sys/class/thermal').glob('thermal_zone*'):
    try: temps[(p/'type').read_text().strip()]=int((p/'temp').read_text())/1000
    except OSError:pass
   append('resources.jsonl',{'utc':now(),'llama_processes':rows,'temperature_c':temps,'loadavg':Path('/proc/loadavg').read_text().strip()})
  except Exception as e:append('resources.jsonl',{'utc':now(),'error':str(e)})
  stop.wait(10)
def expected(t):
 g=t.get('gas_index');d=t.get('distance_cm')
 if not isinstance(g,(int,float)) or not 0<=g<=1023 or not t.get('echo_ok') or not isinstance(d,(int,float)) or not 1.5<=d<=400 or g>=600 or d<15 or (g>=300 and d<30):return ['high','critical',True]
 if g>=300 or d<30:return ['medium','warning',False]
 return ['low','normal',False]
def tel(g,d,e=True):return {'gas_raw':round(g/1.32),'gas_index':g,'distance_cm':d,'echo_ok':e}
cases=[('normal',tel(105,150)),('gas_isolado',tel(420,120)),('presenca_20cm',tel(110,20)),('risco_combinado',tel(450,20))]
results=[]
threads=[threading.Thread(target=monitor),threading.Thread(target=resources)]
for t in threads:t.start()
try:
 # Non-actuating negative API probes; requests must be rejected.
 for p in ['/api/led/off','/api/buzzer/off','/api/reactive/off']:
  code,resp=http(p,method='POST')
  append('api_protecao.jsonl',{'utc':now(),'path':p,'http_code':code,'response':resp,'expected_rejection':code==409})
 for rep in range(1,4):
  for n,t in cases:
   started=time.monotonic()
   code,res=http('/api/evaluate',{'telemetry_override':t,'event_type':f'final_{n}_{rep}','query':''},timeout=420)
   a=res.get('assessment',{});m=res.get('metrics',{});exp=expected(t)
   row={'utc':now(),'id':f'{n}_r{rep}','input':t,'http_code':code,'expected':exp,'result':res,'wall_sec':round(time.monotonic()-started,3),'decision_ok':[a.get('severity'),a.get('led_state'),a.get('buzzer_active')]==exp,'isolated':res.get('evaluation_mode')=='simulated' and m.get('physical_actuation') is False}
   append('benchmark.jsonl',row);results.append(row)
   print(row['id'],row['decision_ok'],row['isolated'],'lat',m.get('latency_sec'),'fallback',m.get('used_fallback'),flush=True)
 # 13th run is a controlled operator query, matching benchmark scope.
 t=tel(450,15)
 code,res=http('/api/evaluate',{'telemetry_override':t,'event_type':'final_pergunta_operador','query':'Qual o risco agora e qual procedimento imediato devo seguir?'},timeout=420)
 a=res.get('assessment',{});m=res.get('metrics',{});exp=expected(t)
 row={'utc':now(),'id':'pergunta_operador','input':t,'http_code':code,'expected':exp,'result':res,'decision_ok':[a.get('severity'),a.get('led_state'),a.get('buzzer_active')]==exp,'isolated':res.get('evaluation_mode')=='simulated' and m.get('physical_actuation') is False}
 append('benchmark.jsonl',row);results.append(row);print(row['id'],row['decision_ok'],row['isolated'],flush=True)
 # Additional controlled failure and near boundary tests.
 for n,t in [('eco_indisponivel',tel(105,-1,False)),('14cm',tel(110,14)),('8cm',tel(108,8))]:
  code,res=http('/api/evaluate',{'telemetry_override':t,'event_type':'final_'+n},timeout=420)
  a=res.get('assessment',{});m=res.get('metrics',{});exp=expected(t)
  append('additional_scenarios.jsonl',{'utc':now(),'id':n,'input':t,'http_code':code,'expected':exp,'result':res,'decision_ok':[a.get('severity'),a.get('led_state'),a.get('buzzer_active')]==exp,'isolated':res.get('evaluation_mode')=='simulated' and m.get('physical_actuation') is False})
  print(n,code,flush=True)
 code,res=http('/api/ask',{'query':'Qual é a condição atual da bancada? Informe a origem da leitura e a orientação segura.'},timeout=420)
 append('live_query.jsonl',{'utc':now(),'http_code':code,'result':res,'expected':expected(res.get('telemetry',{}))})
 metrics=[x['result']['metrics'] for x in results]
 real=[m for m in metrics if not m.get('used_fallback')];lats=[m['latency_sec'] for m in real]
 summary={'total':len(results),'conformity':sum(x['decision_ok'] for x in results),'isolated':sum(x['isolated'] for x in results),'fallbacks':len(metrics)-len(real),'raw_decisions':sum(bool(m.get('slm_raw_matched')) for m in metrics),'raw_tools':sum(bool(m.get('slm_tools_matched')) for m in metrics),'guardrails':sum(bool(m.get('guardrail_overrode')) for m in metrics),'latency_mean_s':statistics.mean(lats) if lats else None,'latency_min_s':min(lats) if lats else None,'latency_max_s':max(lats) if lats else None,'prefill_mean':statistics.mean([m['prefill_tok_per_sec'] for m in real]) if real else None,'gen_mean':statistics.mean([m['gen_tok_per_sec'] for m in real]) if real else None}
 (out/'summary.json').write_text(json.dumps(summary,indent=2));print('SUMMARY',summary,flush=True)
except Exception as e:
 append('errors.jsonl',{'utc':now(),'error':repr(e)});raise
finally:
 stop.set()
 for t in threads:t.join(timeout=15)
 print('EVIDENCE',out,flush=True)
