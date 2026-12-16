/** Mirrors interlock/schema.py. UI transport types follow api.py. */
export const verdicts = ['complies', 'deviates', 'missing', 'needs_human'] as const
export type Verdict = typeof verdicts[number]
export const interfaceStates = ['PASS', 'INVESTIGATE', 'INDETERMINATE'] as const
export type State = typeof interfaceStates[number]
export const ruleIds = ['fault_duty', 'voltage_match', 'secondary_protection', 'ups_bypass', 'chiller_feeder', 'generator_ats', 'ground_fault', 'not_screened'] as const
export const packageTypes = ['transformer', 'switchboard', 'switchgear', 'panelboard', 'ups', 'chiller', 'feeder', 'generator', 'utility', 'ats', 'other'] as const
export type PackageType = typeof packageTypes[number]
export const dateStates = ['on_track', 'at_risk', 'past_order_by'] as const
export const equivalentStates = ['supported', 'needs_human', 'falls_short'] as const
export type EquivalentState = typeof equivalentStates[number]
export const equivalentVerdicts = ['equivalent_found', 'no_verified_equivalent'] as const
export interface Cite { doc: string; page: number; quote: string; verified: boolean }
export interface Evidence extends Cite { value: string | null; unit: string | null }
export interface Requirement extends Cite {
  id: string; package: string; heading: string; parameter: string; kind: 'numeric' | 'words'
  operator: '=' | '>=' | '<=' | 'range' | 'standard' | 'text'; value: string | null
  value_max: string | null; unit: string | null; standard: string | null; confidence?: number | null
}
export interface Finding {
  requirement_id: string; doc: string; verdict: Verdict; confidence: number
  evidence: Evidence | null; reason: string; decided_by: 'code' | 'model' | 'none'; needs: string[]
}
export interface PackageValue { value: number; unit: string; cite: Cite }
export type ClockBasis = 'approval' | 'order' | 'unknown'
export interface LeadTime { weeks_min: number; weeks_max: number; basis: ClockBasis; cite: Cite | null }
export interface Bid { bidder: string; doc: string; price: PackageValue | null; qualifications: Cite[]; lead_time?: LeadTime | null }
export interface PackageRecord {
  package: string; type: PackageType
  doc: string; supplier_doc: boolean; values: Record<string, PackageValue | null>
}
export interface InterfaceInput { package: string; name: string; value: number; unit: string; cite: Cite }
export interface InterfaceResult {
  rule: typeof ruleIds[number]
  from_package: string; to_package: string; state: State; inputs: InterfaceInput[]; calc: string
  result: number | null; limit: number | null; margin_pct: number | null
  assumptions: string[]; action: string; needs: string[]; confidence: number
}
export interface RunInfo {
  tool: string; model: string | null; input_tokens: number; output_tokens: number
  cost_usd: number; cost_known?: boolean; seconds: number; cache_hits: number; log_id: string
}
interface Output { run: RunInfo; error: string | null }
export interface InterfaceRun extends Output { results: InterfaceResult[]; study_update_request: string | null }
export interface ExtractResult extends Output {
  doc: string; first_page: number; last_page: number; requirements: Requirement[]
  not_requirements: { page: number; text: string; category: 'heading' | 'admin' | 'definition' | 'informational' | 'reference' | 'other' }[]
  coverage: { units: number; accounted: number; requirements: number; rejected_quotes: number; empty_pages: number[]; ocr_pages?: number[]; unaccounted: string[] }
  needs_human: string[]
}
export interface SubmittalResult extends Output { doc: string; package: PackageRecord | null; findings: Finding[]; counts: Record<string, number>; needs_human: string[] }
export interface Repoint { id: string; old_page: number; new_page: number | null; status: 'unchanged' | 'moved' | 'stale' | 'removed'; confidence?: number | null }
export interface Change {
  type: 'modified' | 'added' | 'removed'; class: 'layout' | 'value' | 'wording'; requirement: boolean
  old: { page: number; text: string } | null; new: { page: number; text: string } | null
  removed_words: string; added_words: string; affected_findings: string[]; affected_interfaces: string[]
  confidence?: number | null
}
export interface ChangeResult extends Output {
  same_document: boolean; addendum_like: boolean; changes: Change[]; repointed: Repoint[]
  rerun: InterfaceResult[]; study_update_request?: string | null; untouched: string[]; counts: Record<string, number>; needs_human: string[]
}
export interface LedgerRow { bidder: string; currency: string; base: number | null; firm: number; estimate: number; unknown_items: string[]; allowances: string[]; known_total: number | null; notes: string[]; converted_total?: number | null }
export interface Award { state: 'recommend' | 'needs_human'; bidder: string | null; reasons: string[]; open_items: string[]; confidence: number; ledger?: LedgerRow[]; questions?: string[] }
export type RecoveryKind = 'expedite' | 'substitute' | 'resequence' | 'air_freight'
export type RecoveryParty = 'supplier' | 'engineer' | 'buyer'
/** An offer the buyer already holds. The saved plan stores picks, not these objects (`schema.py` RecoveryOffer). */
export interface RecoveryOffer {
  item: string; kind: RecoveryKind; party: RecoveryParty
  lead_time_weeks_min: number; lead_time_weeks_max: number; lead_time_cite: Cite
  premium?: number | null; currency?: string | null; premium_cite?: Cite | null
  approved_by?: string | null; approved_on?: string | null
  valid_until?: string | null; valid_cite?: Cite | null
  substitute_findings?: string[]; substitute_screens?: string[]
}
/** Cheapest supplied offers that bring late items back on time. `picks` are `<item>: <kind> offer <n>`. */
export interface RecoveryPlan {
  state: 'firm' | 'needs_human'
  picks: string[]
  total_premium: number | null
  currency: string | null
  lines: string[]
  open_items: string[]
  confidence: number
}
export interface DateResult {
  item: string; order_by_earliest: string; order_by_latest: string; spare_days_min: number; spare_days_max: number
  state: typeof dateStates[number]; calc: string; confidence?: number | null
  approve_by?: string | null; submit_by?: string | null; cycles?: number; drivers?: string[]; action?: string; rank?: number | null
}
export interface LevelResult extends Output { rows: { requirement_id: string; cells: { bidder: string; finding: Finding }[]; shared_gap: boolean }[]; award: Award | null; delivery?: DateResult[] }
export interface DateRun extends Output { results: DateResult[]; recovery?: RecoveryPlan | null }
/** One parsed schedule.csv row. `row` is the spreadsheet row (the header is row 1, so the first record is row 2). Activity is stored raw. */
export interface ScheduleRow { row: number; activity: string; need_by: string; item: string }
export interface ScheduleStep { rows: ScheduleRow[] }
/** One open finding or non-PASS screen on a library sheet (`schema.py` OpenRow). */
export interface OpenRow {
  kind: 'finding' | 'screen'; ref: string; state: string; reason: string
  confidence: number | null; cite: Cite | null
}
/** One library sheet judged on its own check and its own screens (`schema.py` EquivalentCandidate). */
export interface EquivalentCandidate {
  id: string; doc: string; manufacturer: string; model: string; sample: boolean
  state: EquivalentState; rank: number | null; open_rows: number; unchecked_rows: number
  rows: OpenRow[]; gate: string; blockers: string[]; warnings: string[]
  package: PackageRecord | null; screens: InterfaceResult[]; confidence: number; error: string | null
}
/** find_equivalents (`schema.py` EquivalentsResult). A supported sheet is a candidate, not an approval. */
export interface EquivalentsResult extends Output {
  package: string; package_type: PackageType; library: string
  verdict: typeof equivalentVerdicts[number]
  candidates: EquivalentCandidate[]; skipped: string[]; needs_human: string[]
}
export interface Reverify {
  total: number; found: number; summary: string
  failures: { file: string; location: string; doc?: string | null; page?: number | null; reason: string }[]
}
export interface ToolCost { cost_usd: number; seconds: number; calls: number }
export interface ScoreMetric {
  id: string; outcome: string; value: number | string | Record<string, number> | Record<string, ToolCost> | null
  target: string; status: 'PASS' | 'FAIL' | 'not run'; reason: string
}
export interface Scorecard {
  set: string; gold: string; pred: string; metrics: Record<string, ScoreMetric>; synthetic?: boolean
  issues: string[]; dangerous_errors: { requirement: string; doc: string; gold: string; predicted: string }[]
  interfaces: { id: string; state?: State; result?: number | null; correct: boolean; reason?: string }[]
  adversarial: { id: string; expect: string; correct: boolean }[]; costs: Record<string, ToolCost>
  reverification: Reverify; exit_code: number
  reliability?: { count: number; uncalibrated: boolean; buckets: { band: string; count: number; accuracy: number | null; mean_confidence: number | null; within_target: boolean | null }[] }
}
export type ToolStep = ExtractResult | SubmittalResult | InterfaceRun | ChangeResult | LevelResult | DateRun | Bid[]
export type Step = ToolStep | Reverify | Scorecard | ScheduleStep | EquivalentsResult
/** A3a substitute evidence: recovery_sub_<n>_check, recovery_sub_<n>_interfaces, recovery_joint_interfaces. */
export const recoveryStepKey = (key: string) => /^recovery_sub_\d+_check$/.test(key) || /^recovery_sub_\d+_interfaces$/.test(key) || key === 'recovery_joint_interfaces'
export interface Review { key: string; decision: 'accept' | 'override' | 'resolve' | 'reopen'; note: string; reviewer: string; time: string }
export interface StepIssue { step: string; tool?: string; error?: string; skipped?: boolean | string; reason?: string }
export interface RevisionSource { old: string; new: string; package?: string | null }
export interface Summary { cost_usd?: number; original_cost_usd?: number; cache_hits?: number; seconds?: number; error?: string | null; project?: string; revisions?: RevisionSource[]; counts?: Record<string, number>; paths?: string[]; steps?: (string | StepIssue)[] }
export interface RunData { id: string; summary: Summary; steps: Record<string, Step>; reviews: Review[]; revisions?: RevisionSource[] }
export interface SavedRun extends Summary { id: string; updated?: string; running?: boolean }
export interface Config { provider: string; model: string | null; key_set: boolean; offline: boolean; private?: boolean }
/** One line of a run's trace.jsonl: a tool call, or a model call made during one (call_id = the tool's run_id). */
export interface TraceRecord {
  kind: 'tool' | 'model'; time: string; seconds: number; cost_usd: number; error: string | null
  run_id?: string; parent_id?: string | null; tool?: string; input_sha256?: string; output_sha256?: string
  call_id?: string | null; model?: string | null; provider?: string; input_tokens?: number; output_tokens?: number
  cached?: boolean; cost_known?: boolean; prompt_hash?: string
}
export interface McpTool { name: string; summary: string; structured_output: boolean; inputs: { name: string; required: boolean; type: string }[] }
export interface McpInfo { mode?: 'local' | 'container'; stdio: Record<string, unknown>; http: { command: string; url: string }; tools: McpTool[] }
