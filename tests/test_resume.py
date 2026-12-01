"""Decision table and a real GoalManager round trip."""
import importlib.util
import pathlib
import types

spec = importlib.util.spec_from_file_location('grr', pathlib.Path(__file__).parents[1] / '__init__.py')
assert spec is not None and spec.loader is not None
grr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(grr)

CFG = dict(grr.DEFAULTS)


def state(status='paused', reason=''):
    return types.SimpleNamespace(status=status, paused_reason=reason)


def test_blocked_resumes_without_budget_reset():
    s = state(reason='judged unachievable: waiting for Romain')
    assert grr.decide(s, 'ok, go', CFG) == ('blocked', False)


def test_judge_failure_resumes():
    s = state(reason='judge API unreachable 5 turns in a row (check ...)')
    assert grr.decide(s, 'go', CFG)[0] == 'judge_failure'


def test_user_pauses_never_resume():
    for reason in ('user-paused', 'bye', 'Arrêt demandé par Romain', ''):
        assert grr.decide(state(reason=reason), 'go', CFG) is None


def test_budget_and_gate_are_opt_in():
    s = state(reason='turn budget exhausted (20/20)')
    assert grr.decide(s, 'go', CFG) is None
    assert grr.decide(s, 'go', {'resume_on': ['budget']}) == ('budget', True)


def test_active_or_missing_goal_untouched():
    assert grr.decide(None, 'go', CFG) is None
    assert grr.decide(state('active', 'judged unachievable: x'), 'go', CFG) is None


def test_commands_and_empty_messages_skipped():
    s = state(reason='judged unachievable: x')
    for msg in ('/goal clear', '  /goal resume', '', '   ', None,
                '[Continuing toward your standing goal] Goal: x'):
        assert grr.decide(s, msg, CFG) is None


def test_reset_budget_override():
    s = state(reason='judged unachievable: x')
    assert grr.decide(s, 'go', {'resume_on': ['blocked'], 'reset_budget': True}) == ('blocked', True)


def test_engine_reminder(tmp_path):
    (tmp_path / 'demo-chantier.json').write_text('{"session_id": "S1"}')
    assert grr.lease_slug('S1', tmp_path) == 'demo-chantier'
    assert grr.lease_slug('other', tmp_path) is None
    paused = types.SimpleNamespace(status='paused')
    active = types.SimpleNamespace(status='active')
    assert 'absent' in grr.engine_reminder('c', None, 1000.0, None)
    assert 'paused' in grr.engine_reminder('c', paused, 1000.0, None)
    assert grr.engine_reminder('c', active, 1000.0, None) is None
    assert grr.engine_reminder('c', None, 1100.0, 1000.0) is None
