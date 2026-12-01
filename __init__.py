"""Resume an auto-paused /goal when the user answers in the session.

Hermes pauses a goal when the judge rules the agent blocked on the user (and for a few
other automatic causes). A typed reply does not lift the pause, so the loop stays idle.
This plugin lifts the pause on the next real user message, for the causes listed in
``resume_on`` only. User pauses (``/goal pause``, ``bye``, ...) are never touched.
"""
import json
import logging
import os
import pathlib
import threading
import time

logger = logging.getLogger(__name__)

PLUGIN = 'goal-resume-on-reply'
CAUSES = {
    'blocked': ('judged unachievable',),
    'judge_failure': ('judge API unreachable', 'judge model returned unparseable'),
    'budget': ('turn budget exhausted',),
    'gate': ('quality gate',),
}
DEFAULTS = {'resume_on': ['blocked', 'judge_failure'], 'reset_budget': None}
SKIP_PREFIXES = ('/', '[Continuing toward your standing goal]')
RACE_SLACK_S = 5.0
_lock = threading.Lock()
LEASE_DIR = pathlib.Path(os.environ.get('CHANTIER_SESSIONS_DIR') or pathlib.Path.home() / '.local/state/chantier-sessions')
REMIND_EVERY_S = 1200.0
_reminded = {}  # session id -> time of the last engine reminder
_replies = {}   # session id -> time of the last real user message


def classify(paused_reason):
    """Return the automatic cause of a pause, or None for a user or unknown pause."""
    reason = (paused_reason or '').strip()
    for cause, prefixes in CAUSES.items():
        if reason.startswith(prefixes):
            return cause
    return None


def decide(state, message, config):
    """Return ``(cause, reset_budget)`` when the goal should resume, else None."""
    if state is None or getattr(state, 'status', None) != 'paused':
        return None
    text = message if isinstance(message, str) else ''
    if not text.strip() or text.lstrip().startswith(SKIP_PREFIXES):
        return None
    cause = classify(getattr(state, 'paused_reason', None))
    if cause is None or cause not in (config.get('resume_on') or []):
        return None
    reset = config.get('reset_budget')
    return cause, (cause in ('budget', 'gate') if reset is None else bool(reset))


def _config():
    cfg = dict(DEFAULTS)
    try:
        from hermes_cli.config import load_config_readonly
        cfg.update(((load_config_readonly().get('plugins') or {}).get(PLUGIN)) or {})
    except Exception:
        logger.debug('%s: config unreadable, using defaults', PLUGIN, exc_info=True)
    return cfg


def _resume(session_id, message, config):
    """Resume the goal when ``decide`` says so; return the context note, else None."""
    from hermes_cli.goals import GoalManager
    manager = GoalManager(session_id=str(session_id))
    decision = decide(manager.state, message, config)
    logger.debug('%s: session %s state=%s decision=%s', PLUGIN, session_id,
                 getattr(manager.state, 'status', None), decision)
    if decision is None:
        return None
    cause, reset = decision
    reason = manager.state.paused_reason
    manager.resume(reset_budget=reset)
    logger.info('%s: goal %s resumed (%s)', PLUGIN, session_id, cause)
    return (f'[goal-resume-on-reply] The standing goal was paused ({reason}). '
            "The user's reply resumed it: keep working toward the goal.")


def lease_slug(session_id, lease_dir=None):
    """Return the chantier slug whose lease names this session, else None."""
    try:
        for path in sorted(pathlib.Path(lease_dir or LEASE_DIR).glob('*.json')):
            if json.loads(path.read_text()).get('session_id') == str(session_id):
                return path.stem
    except Exception:
        logger.debug('%s: lease scan failed', PLUGIN, exc_info=True)
    return None


def engine_reminder(slug, state, now, last):
    """Return a context note when a chantier session has no running goal engine."""
    if state is not None and getattr(state, 'status', None) not in ('paused',):
        return None
    if last is not None and now - last < REMIND_EVERY_S:
        return None
    what = 'paused' if state is not None else 'absent'
    return (f'[goal-resume-on-reply] Chantier session {slug}: the /goal engine is {what}. '
            'Re-arm it (chantier-moteur arm-goal) before continuing the work, '
            'or say why it stays off.')


def _engine_note(session_id, message):
    if isinstance(message, str) and message.lstrip().startswith(SKIP_PREFIXES):
        return None
    slug = lease_slug(session_id)
    if slug is None:
        return None
    from hermes_cli.goals import load_goal
    now = time.time()
    with _lock:
        note = engine_reminder(slug, load_goal(str(session_id)), now, _reminded.get(str(session_id)))
        if note:
            _reminded[str(session_id)] = now
    if note:
        logger.info('%s: engine reminder session=%s chantier=%s', PLUGIN, session_id, slug)
    return note


def pre_llm_call(session_id=None, user_message=None, **_):
    logger.debug('%s: pre_llm_call session=%s', PLUGIN, session_id)
    if not session_id:
        return None
    if isinstance(user_message, str) and user_message.strip() \
            and not user_message.lstrip().startswith(SKIP_PREFIXES):
        with _lock:
            _replies[str(session_id)] = time.time()
    try:
        note = _resume(session_id, user_message, _config())
        if not note:
            note = _engine_note(session_id, user_message)
    except Exception:
        logger.warning('%s: resume failed', PLUGIN, exc_info=True)
        return None
    return {'context': note} if note else None


def post_llm_call(session_id=None, **_):
    """Catch a reply typed while the judge was still deciding: the pause lands after it."""
    logger.debug('%s: post_llm_call session=%s', PLUGIN, session_id)
    if not session_id:
        return None
    with _lock:
        replied = _replies.pop(str(session_id), None)
    if replied is None:
        return None
    try:
        from hermes_cli.goals import load_goal
        state = load_goal(str(session_id))
        paused_at = getattr(state, 'last_turn_at', None) or 0
        if replied >= paused_at - RACE_SLACK_S:
            _resume(session_id, 'reply', _config())
    except Exception:
        logger.warning('%s: late resume failed', PLUGIN, exc_info=True)
    return None


def register(ctx):
    ctx.register_hook('pre_llm_call', pre_llm_call)
    ctx.register_hook('post_llm_call', post_llm_call)
