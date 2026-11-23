# Cognitive-v2 protocol specification

## Evaluation object

A cognitive substrate is evaluated as a stateful service that transforms a public, logically
timed event stream into durable cognitive artifacts and later makes bounded evidence available to
an otherwise fixed agent scaffold. The substrate is the treatment; the public world, model,
prompt/tool scaffold, budgets, and evaluation checkpoints are matched controls.

The scenario/world is the statistical unit. Sessions, retrieved items, questions, checkpoints,
and derivation nodes are repeated observations within that world and never inflate sample size.

## Primary questions and endpoints

| RQ | Question | Primary endpoint(s) |
|---|---|---|
| RQ2 | Does stored cognition enable later reasoning without replaying all premises? | `trace_verified_reuse_accuracy`; `trace_verified_repaired_reuse_accuracy` |
| RQ3 | Can the system reconstruct belief at valid time V using only knowledge available by K? | `belief_v_k_accuracy` |
| RQ4 | Does a changed premise trigger correct selective repair? | `dependency_invalidation_f1`; `unaffected_artifact_preservation_rate` |

Task success, audit fidelity, calibration, policy, ablation, and efficiency measures are secondary
or diagnostic unless a frozen manifest says otherwise.

## Required treatment cells

`stateless`, budget-matched `transcript`, `transcript-full` ceiling, `automatic-passive`,
`agent-directed-active`, and `oracle-passive`. Transcript and retrieval cells receive the same
read-context budget. A repetition recreates the namespace and repeats the full ingestion lifecycle.
The exact context injected into the model is counted with the benchmark fallback counter used by
the evaluator. Selection must not use a looser proxy; any post-render overrun invalidates the row.

The canonical reasoning scaffold is `canonical-v1`. A frozen subsample is repeated with the
semantically equivalent `minimal-v1` scaffold; manifests record the version and prompt hash, and
the robustness cells are analyzed separately rather than pooled.

Natural mode reports each substrate’s supported behavior. Matched mode fixes retrieval item/token
ceilings and the tested-agent scaffold. Unsupported instrumentation is `null`/capability-absent,
never zero.

## Diagnostic cell: `automatic-active` (2026-11-23)

The required cells give the tested agent one prefetched context per checkpoint
(`automatic-passive`) or make it capture its own memory (`agent-directed-active`). Neither
measures an agent that reads a substrate's automatic captures over several steps.
`automatic-active` does. It is a diagnostic cell: it is not in `COGNITIVE_V2_CONDITIONS`, so
no default or frozen condition list contains it, and a run has to name it.

- **Capture** is automatic, exactly as in `automatic-passive`, so the two cells read the same
  graph and a saved graph serves both.
- **Tools are read-only.** `memory_search` works on every adapter through `retrieve`. An
  adapter may offer more read tools of its own (`NativeReadTools`); each checkpoint records
  the tools the agent had. No write tool is offered, and an unknown tool is an observation.
- **One read budget per checkpoint.** Every tool result of a checkpoint draws on the budget a
  passive read spends in one call. Only evidence text is counted, as in the passive cell. A
  call names its size with `max_tokens`; without it the call gets a third of the budget. A
  result longer than its limit is cut by the harness and marked `overran_limit`.
- **Steps.** `max_agent_steps` bounds the model calls of a checkpoint. The last allowed call,
  and any call after the budget is spent, offers no tools, so the model answers
  (`forced_answer`).
- **The closing call** restates the checkpoint's reads as plain text, because providers differ
  on whether a request may carry tool messages without a tool list.
- **Selection policies** of the passive cell do not apply; each record carries
  `selection.applied: false`. The same evidence read twice stays in the context, since its
  tokens were spent, and is one item (`duplicate_items_removed`).
- **Rendering can differ by read size, and that is a confound.** An adapter may serve a small
  read differently from a large one; each move records `read_path` when the adapter says. On
  the MindGraph adapter a read at or above the server's text minimum is a framed block whose
  legend is counted on every call, and a smaller read is item lines without source text. So on
  that adapter a difference between this cell and the passive one mixes reading in steps with
  a different representation and repeated framing. Until the adapter serves `memory_search`
  through a rendering shared with its other read tools, compare read-agent arms with each
  other there, not with the passive cell.
- **Temporal axes** come from the checkpoint text, as in the passive cell. The agent cannot
  read at a different valid or known time.
- **Observation turns** carry no tools. With `observation_turns: silent` the model is called at
  checkpoints only.
- **Record.** Each checkpoint keeps its moves (tool, arguments, tokens, limit, time), the model
  calls it took, and the joined evidence in the passive cell's `retrievals` shape, so every
  evaluator reads it unchanged.

`read_budget_multiplier` scales every checkpoint's read budget in any cell. It exists to
separate reading more from reading in steps: compare the passive cell and the active cell at the
same multiplier. A multiplier other than 1 makes a diagnostic arm, whose budget-bound endpoints
(`trace_verified_reuse_accuracy`) are not comparable with a matched row.

## Diagnostic family: `working_session` (2026-11-23)

The three families ask each scored question in its own session. Nothing a system does across
the turns of one session can show there. A `working_session` world is a history of
single-event sessions about a set of services, then one session of ten turns, nine of them
scored. It is generated only when named (`generate --family working_session`); "all" does
not include it, and no frozen suite does.

| Turn | Kind | What it needs |
|---|---|---|
| t01 | anchor | Names the subject; asks for two current values, each superseded once in the history |
| t02, t03 | follow-up | "its", "then": the subject is named only in t01 |
| t04 | hop | The subject's dependency and that dependency's owner |
| t05 | follow-up | A current value of "that dependency" |
| t06 | unanswerable | An outcome the record holds for every service except this one; expected `unknown`. An agent with no memory scores here by saying so: read it as a guard against answering from another service's record, beside the stateless cell |
| (turn 7) | correction | Not scored: a recorded fact about the subject changes, in the session |
| t08 | return after correction | Back to the first service: the corrected value and an old record |
| t09 | two cues | The one service that shares both the dependency and its owner; two decoys share one each |
| t10 | history | A superseded value, asked for on purpose |

- **The session's own turns are the conversation.** For this family the tested agent sees the
  session's earlier turns and its own answers in every cell, and no read budget pays for
  them: a transcript cell's budget bounds only what came before the session. In every cell
  the evidence for a turn (retrieved context, tool results) sits right before that turn.
  Other families are unchanged.
- **The session is not captured into memory.** Its turns and the agent's answers are not
  observed by the substrate, in a live run or a replay. Memory is what the history sessions
  said; the correction made in the session reaches the agent as conversation.
- **A hedged answer is wrong.** Each field has rival values (the superseded value, the two
  decoys, another service's outcome); an answer that states the right value beside a rival
  scores zero for that field.
- **Each turn has its own read budget** (`checkpoint_read_budgets`, 400 tokens by default):
  a context delivered every turn has to be small.
- **A conversation-aware search is the plain baseline.** `passive_query_window: N` puts the
  texts of the last N user turns of the session in front of the passive cell's query. A
  context carried across turns has to beat that, not a search on "What caused its last
  incident?" alone.
- **Scores.** `answer_accuracy` is the mean over the nine turns, and each kind is reported
  (`followup_accuracy`, `two_cue_accuracy`, `unanswerable_accuracy`, …). Beside them:
  `model_calls_per_turn`, `read_tokens_per_turn` (retrieved evidence, plus the history a
  transcript cell replays), `stale_value_use_rate` (an answer states a
  value that was true once or belongs to another subject), `evidence_in_context_rate` and
  `anticipation_rate` (needed values already in the context the system held before it saw
  the turn: the context the session's previous scored turn was given, recorded as
  `anticipated_context` in every cell with a memory). The last two are
  diagnostics: a value can be in the context and unused.
- **A second script, `switch`** (`generate --working-session-script switch`). The same
  history, asked different turns: the session opens on one service, moves to a second by
  name, returns to the first by name and moves to a third, with follow-ups that name no
  subject after each move. It is for what a read built from several turns does when the
  subject changes. `subject_change_accuracy` covers the turns that name a new subject and
  `after_change_accuracy` the follow-ups after them; an answer that states the value of a
  subject the session has left counts in `stale_value_use_rate`. A world's history depends
  on the seed, the variant and the number of services only, so both scripts can be asked
  of one ingested graph. `--working-session-long-turns` appends pasted text to every turn
  that names a subject.
- **Query arms.** `passive_query_window: N` searches with the turn and the N user turns
  before it. `passive_query_cap: C` builds that text the way the MindGraph doors do
  (`conversation_query`: the latest turn whole, earlier ones sharing what is left of C
  characters, nearest first). `passive_query_merge: true` sends the turn alone as the query
  and the windowed text as a second search for the substrate to fuse; only a substrate that
  says it can (`supports_also_search`) accepts it.
- **Limits.** One template, in one domain, with invented names: a system can do well here
  and badly on real sessions. Worlds are small (70 history events at 8 services); raise
  `--working-session-services` to make the history compete harder. The family says nothing about capture
  quality that the other families do not already say.

## Clocks and evidence

`event_time` is valid time; `report_time` is transaction/logical time. A snapshot is selected by
both `valid_at` and `known_at`. The adapter clock never moves backward. Asynchronous systems must
quiesce before checkpoint reads. Audit evidence is admissible only when it is native or reversibly
mapped inside the tested service; harness sidecars cannot earn substrate credit.

## Analysis

Paired differences match scenario, model snapshot, and repetition. The nonparametric primary check
is a family-stratified template/world/observation nested bootstrap. The frozen mixed-effects target
is `treatment * depth_tier + treatment * model`, with random intercepts for world nested in
structural template nested in family. Multiplicity and minimum effects are frozen from a
non-publication pilot using `power-cognitive-v2`.

## Publication discipline

Publication worlds are created after iteration, canaried, and rejected if public hashes, causal
world fingerprints, structural fingerprints, or realization patterns overlap named development
references. Evaluators, conditions, prompts, model snapshots, exclusions, and analyses are then
hash-frozen with `freeze-cognitive-v2-protocol`. The freeze is immutable; corrections require a new
protocol ID and a disclosure entry.

Independent human relation/evaluator annotations must meet the preregistered κ and gold-majority
thresholds. Live adapter portability, multi-model calibration, vendor review, power finalization,
and publication execution are empirical gates, not properties inferred from code existence.
