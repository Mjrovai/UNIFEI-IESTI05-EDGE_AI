import sys, json, datetime, urllib.request, time
from pathlib import Path
sys.path.insert(0,'/app/python')
from inference import SLMInferenceClient
from utils import load_config
def status():
 with urllib.request.urlopen('http://127.0.0.1:5000/api/status',timeout=5) as res:return json.load(res)
before=status()
cfg=load_config('/app/config.yaml')
cfg['slm']['base_url']='http://127.0.0.1:1/v1'
cfg['slm']['timeout_sec']=1
client=SLMInferenceClient(cfg)
client.candidate_urls=['http://127.0.0.1:1/v1']
calls=[]
tools={'set_led_state':lambda status: calls.append(['led',status]) or {'advisory':True},'set_buzzer':lambda active: calls.append(['buzzer',active]) or {'advisory':True}}
telemetry={'gas_index':105,'distance_cm':8.0,'echo_ok':True}
ass=client.analyze_telemetry(telemetry,tools,max_retries=1)
time.sleep(1)
after=status()
result={'utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'scope':'isolated client in live UNO Q container; actual llama-server not stopped; no physical actuator commands','input':telemetry,'assessment':ass.model_dump(),'metrics':client.last_metrics,'advisory_calls':calls,'reactive_before':before['reactive_mode'],'reactive_after':after['reactive_mode'],'polls_before':before['metrics']['total_sensor_polls'],'polls_after':after['metrics']['total_sensor_polls']}
result['passed']=ass.severity=='high' and ass.led_state=='critical' and ass.buzzer_active is True and bool(client.last_metrics.get('used_fallback')) and after['reactive_mode'] and result['polls_after']>result['polls_before']
print(json.dumps(result,ensure_ascii=False))
assert result['passed']
