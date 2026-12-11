"""Regressoes offline da revisao; nao representam ensaios fisicos."""
from pathlib import Path
from unittest.mock import MagicMock
import sys
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from main import EdgeSafetyOrchestrator
from hardware import HardwareInterface
from inference import evaluate_safety_policy
from scripts.build_submission_package import build_package
from test_jonny_integration_unit import _sample_config


def test_thresholds_and_missing_sensor(tmp_path):
    cfg = _sample_config(tmp_path)
    for d, expected in [(14.0, ('high','critical',True)), (15.0, ('medium','warning',False)), (20.0, ('medium','warning',False)), (30.0, ('low','normal',False))]:
        assert evaluate_safety_policy({'gas_index':110,'distance_cm':d,'echo_ok':True},cfg)[:3] == expected
    assert evaluate_safety_policy({'gas_index':None,'distance_cm':50,'echo_ok':True},cfg)[:3] == ('high','critical',True)


def test_rpc_failure_retries_without_manual_override(tmp_path):
    cfg = _sample_config(tmp_path)
    hw = MagicMock(spec=HardwareInterface)
    hw.last_telemetry = {}; hw.last_diag = {}
    hw.read_sensors.return_value = {'gas_index':None,'distance_cm':-1,'echo_ok':False,'rpc_ok':False}
    hw.read_diagnostics.return_value = {}
    hw.set_led_state.side_effect = [False, True]
    hw.set_buzzer.side_effect = [False, True]
    orch = EdgeSafetyOrchestrator(cfg,hw=hw,base_dir=tmp_path)
    orch.poll_step(now_monotonic=100)
    assert orch._applied_led is None and orch._applied_buzzer is None
    orch.poll_step(now_monotonic=101)
    assert orch._applied_led == 'critical' and orch._applied_buzzer is True
    assert hw.set_led_state.call_count == hw.set_buzzer.call_count == 2


def test_package_rejects_missing_and_empty_video(tmp_path):
    (tmp_path/'Report').mkdir()
    for n in ['Grupo_Guilherme_Final_Report.pdf','Technical_Specifications.pdf']:
        (tmp_path/'Report'/n).write_bytes(b'pdf fixture')
    with pytest.raises(FileNotFoundError, match='MP4'):
        build_package(tmp_path,'Grupo_Guilherme','edge_safety_copilot')
    (tmp_path/'Video').mkdir()
    (tmp_path/'Video'/'empty.mp4').touch()
    with pytest.raises(FileNotFoundError, match='MP4'):
        build_package(tmp_path,'Grupo_Guilherme','edge_safety_copilot')


def test_dashboard_displays_operator_response_separately():
    from main import DASHBOARD_HTML
    assert 'id="operator_answer"' in DASHBOARD_HTML
    assert 'const data = await response.json()' in DASHBOARD_HTML
    assert 'answer.textContent = data.assessment.report' in DASHBOARD_HTML
    refresh = DASHBOARD_HTML.split('async function refreshStatus()', 1)[1].split('async function askCopilot()', 1)[0]
    assert 'operator_answer' not in refresh
