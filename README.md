# goal-resume-on-reply

Hermes Agent plugin. When `/goal` auto-pauses because the judge ruled the agent blocked on you, replying in the session does nothing: the pause stays until you type `/goal resume`. This plugin resumes the goal on your next real message.

## Behavior

Hooks: `pre_llm_call`, `post_llm_call`. On a real user message, if the session's goal is paused for an automatic cause listed in `resume_on`, the goal resumes before the turn runs. The judge then evaluates that turn as usual, and may pause again if the agent is still blocked.

| Cause | Pause reason prefix | Default |
| --- | --- | --- |
| `blocked` | `judged unachievable` | on |
| `judge_failure` | `judge API unreachable`, `judge model returned unparseable` | on |
| `budget` | `turn budget exhausted` | off |
| `gate` | `quality gate` | off |

A reply sent while the judge was still deciding (typed ahead, queued) reaches the hook before the pause is written; `post_llm_call` catches that case and resumes right after the reply turn.

User pauses (`/goal pause`, any other reason) are never resumed. Messages starting with `/` are ignored. The agent gets a one-line context note saying the goal was resumed and why.

## Config (`~/.hermes/config.yaml`)

```yaml
plugins:
  goal-resume-on-reply:
    resume_on: [blocked, judge_failure]
    reset_budget: null   # null = reset only for budget and gate causes
```

## Install

```
hermes plugins install <owner>/goal-resume-on-reply
hermes plugins enable goal-resume-on-reply
```

MIT licensed.
