/**
 * AUTO-GENERATED — do not edit.
 *
 * Regenerate via:
 *   make regen-ts-client
 *
 * Source of truth:
 *   contracts/json-schema/_bundle.json
 */
export type DecidedAt = string;
export type DecidedBy = "user" | "policy" | "auto";
export type Decision = "approved" | "rejected" | "deferred";
export type Id = string;
export type OwnerId = string;
export type ProposalId = string;
export type Rationale = string | null;
export type WorkspaceId = string;
export type DecisionId = string;
export type Error = string | null;
export type ExecutedAt = string;
export type Id1 = string;
export type OwnerId1 = string;
export type ProposalId1 = string;
export type Status = "succeeded" | "failed" | "skipped";
export type WorkspaceId1 = string;
export type ActionKind = "notify" | "create_experiment" | "create_briefing" | "request_user_input" | "tag_measurement";
export type Capability = string;
export type Id2 = string;
export type OwnerId2 = string;
export type ProposedAt = string;
export type Rationale1 = string;
export type RunId = string;
export type WorkspaceId2 = string;
export type CreatedAt = string;
export type Id3 = string;
export type Kind = "narrative" | "chart_spec" | "experiment_plan" | "intervention_proposal";
export type OwnerId3 = string;
export type RunId1 = string;
export type WorkspaceId3 = string;
export type EmittedAt = string;
export type Id4 = string;
export type Kind1 =
  | "run_started"
  | "run_completed"
  | "run_failed"
  | "observation"
  | "proposal_created"
  | "proposal_approved"
  | "proposal_rejected"
  | "execution_succeeded"
  | "execution_failed"
  | "artifact_created";
export type OwnerId4 = string;
export type RunId2 = string | null;
export type WorkspaceId4 = string;
export type EndedAt = string | null;
export type Id5 = string;
export type OwnerId5 = string;
export type PluginId = string;
export type StartedAt = string;
export type Status1 = "running" | "completed" | "failed" | "cancelled";
export type TriggerKind = "cron" | "ingest_event" | "metric_threshold" | "manual";
export type WorkspaceId5 = string;
export type Capabilities = string[];
export type Description = string;
export type Name = string;
export type PluginId1 = string;
export type Triggers = ("cron" | "ingest_event" | "metric_threshold" | "manual")[];
export type Version = string;
export type At = string;
export type Color = string | null;
export type End = string | null;
export type Kind2 = "point" | "range";
export type Text = string;
export type Aggregation = "raw" | "hourly" | "daily";
export type AnnotationsEnabled = boolean;
export type ChartKind = "line" | "bar" | "area" | "scatter";
export type Metric = string;
export type RangeDays = number;
export type Kind3 = "measurement" | "finding" | "observation" | "external";
export type Ref = string;
export type Evidence = EvidenceRef[];
export type Text1 = string;
export type Confidence = number;
export type Reason = string | null;
export type Description1 = string;
export type Kind4 = string;
export type Metric1 = string | null;
export type DaysUntilSufficient = number | null;
export type DaysWithData = number | null;
export type IsSufficient = boolean | null;
export type Note = string | null;
export type ObservationCount = number | null;
export type Absolute = number | null;
export type Direction = ("up" | "down" | "flat") | null;
export type Pct = number | null;
export type Unit = string | null;
export type HardwareId = string | null;
export type Id6 = string;
export type Model = string | null;
export type Name1 = string;
export type OwnerId6 = string;
export type SourceId = string;
export type WorkspaceId6 = string;
export type Kind5 = string | null;
export type Label = string | null;
export type PValue = number | null;
export type Value = number | null;
export type Lever = string | null;
export type MetricA = string;
export type MetricB = string;
export type Outcome = string | null;
export type RequiredDays = number | null;
export type SuggestedProtocol = string | null;
export type Verdict = string | null;
export type End1 = string | null;
export type Label1 = string | null;
export type N = number | null;
export type Start = string | null;
export type Claim1 = string;
export type Confidence1 = ("low" | "medium" | "high") | null;
export type Confounders = Confounder[];
export type FindingType = string | null;
export type Limitations = string[];
export type Metric2 = string;
export type Prose = string;
export type SchemaVersion = number;
export type Label2 = string | null;
export type SourcePluginId = string | null;
export type Sources = SourceRef[];
export type Alternate = string;
export type AlternateCopies = number;
export type CallQuality = string;
export type Category = "pathogenic" | "benign" | "uncertain" | "conflicting" | "other";
export type Chromosome = string;
export type Conditions = string;
export type Conflicting = boolean;
export type Depth = number | null;
export type DetailsTruncated = boolean;
export type Gene = string;
export type Genotype = string;
export type GenotypeQuality = number | null;
export type Hgvs = string;
export type Position = number;
export type Reference = string;
export type ReviewStars = number;
export type SourceClassification = string;
export type SourceReviewStatus = string;
export type SourceUrl = string;
export type VariationId = string;
export type Confirmation = string;
export type OwnerId7 = string;
export type WorkspaceId7 = string;
export type DeletedReports = number;
export type Id7 = string;
export type OwnerId8 = string;
export type WorkspaceId8 = string;
export type Assembly = "GRCh37" | "GRCh38";
export type CreatedAt1 = string;
export type FileName = string;
export type Id8 = string;
export type OriginalRetained = boolean;
export type OwnerId9 = string;
export type Sha256 = string;
export type WorkspaceId9 = string;
export type OwnerId10 = string;
export type Annotations = GeneticAnnotation[];
export type Assembly1 = "GRCh37" | "GRCh38";
export type AssemblyInFile = boolean;
export type CreatedAt2 = string;
export type DocumentId = string;
export type EngineVersion = string;
export type FileName1 = string;
export type Id9 = string;
export type InputFormat = string;
export type InputSha256 = string;
export type Limitations1 = string[];
export type MatchedAnnotations = number;
export type MatchedLoci = number;
export type OmittedAnnotations = number;
export type OwnerId11 = string;
export type Assembly2 = "GRCh37" | "GRCh38";
export type ExcludedReferenceRecords = number;
export type IndexVersion = string;
export type InstalledAt = string;
export type RecordCount = number;
export type ReleaseDate = string;
export type Sha2561 = string;
export type SourceUrl1 = string;
export type ReferenceMismatchLoci = number;
export type UnmatchedLoci = number;
export type Warnings = string[];
export type WorkspaceId10 = string;
export type CreatedAt3 = string;
export type EngineVersion1 = string;
export type Id10 = string;
export type ReferenceRelease = string;
export type Reports = GeneticReportVersion[];
export type WorkspaceId11 = string;
export type Documents = GeneticDocument[];
export type NextCursor = string | null;
export type OwnerId12 = string;
export type WorkspaceId12 = string;
export type Confirmed = boolean;
export type OwnerId13 = string;
export type WorkspaceId13 = string;
export type Assembly3 = ("GRCh37" | "GRCh38") | null;
export type BytesDownloaded = number;
export type Message = string;
export type RecordsIndexed = number;
export type StartedAt1 = string | null;
export type State = "idle" | "downloading" | "indexing" | "complete" | "failed" | "interrupted";
export type References = GeneticReference[];
export type Assembly4 = "GRCh37" | "GRCh38";
export type Confirmed1 = boolean;
export type OwnerId14 = string;
export type WorkspaceId14 = string;
export type ErrorKind = string;
export type Id11 = string;
export type Message1 = string;
export type OccurredAt = string;
export type OwnerId15 = string;
export type PayloadRef = string | null;
export type RunId3 = string;
export type WorkspaceId15 = string;
export type EndedAt1 = string | null;
export type ErrorsCount = number;
export type Id12 = string;
export type MeasurementsCount = number;
export type OwnerId16 = string;
export type SourceId1 = string;
export type StartedAt2 = string;
export type Status2 = "running" | "succeeded" | "failed" | "partial" | "cancelled";
export type WorkspaceId16 = string;
export type Claims = Claim[];
export type Metric3 = string | null;
export type Severity = "info" | "watch" | "alert";
export type Summary = string;
export type Method = "text" | "ocr" | "csv";
export type Page = number;
export type Text2 = string;
export type AccessedOn = string;
export type Id13 = string;
export type Scope = string;
export type Title = string;
export type Url = string;
export type Loinc = string;
export type Name2 = string;
export type Unit1 = string;
export type Markers = LabImportMarker[];
export type Confirmation1 = string;
export type DeleteResults = boolean;
export type OwnerId17 = string;
export type WorkspaceId17 = string;
export type Explanation = string;
export type FileName2 = string;
export type Id14 = string;
export type LinkedResultCount = number;
export type OwnerId18 = string;
export type WorkspaceId18 = string;
export type DeletedResults = number;
export type Id15 = string;
export type OwnerId19 = string;
export type WorkspaceId19 = string;
export type CreatedAt4 = string;
export type FileName3 = string;
export type Id16 = string;
export type OwnerId20 = string;
export type Pages = LabDocumentPage[];
export type Confirmed2 = boolean;
export type Lab = string;
export type Loinc1 = string;
export type MarkerName = string;
export type Panel = string;
export type ReferenceHigh = string;
export type ReferenceLow = string;
export type RowId = string;
export type SpecimenDatetime = string;
export type Unit2 = string;
export type Value1 = string;
export type Rows = LabReviewRow[];
export type Sha2562 = string;
export type Status3 = "draft" | "committed";
export type Warnings1 = string[];
export type WorkspaceId20 = string;
export type CommittedAt = string | null;
export type CreatedAt5 = string;
export type FileName4 = string;
export type Id17 = string;
export type Sha2563 = string;
export type Documents1 = LabImportIndexItem[];
export type NextCursor1 = string | null;
export type OwnerId21 = string;
export type WorkspaceId21 = string;
export type Id18 = string;
export type Inserted = number;
export type OwnerId22 = string;
export type ReportUrl = string;
export type ResultCount = number;
export type Unchanged = number;
export type Updated = number;
export type WorkspaceId22 = string;
export type FileName5 = string;
export type Id19 = string;
export type ImportedAt = string;
export type Limitations2 = string[];
export type OwnerId23 = string;
export type ReportVersion = string;
export type Comparator = string | null;
export type AbsoluteChange = number;
export type Method1 = string;
export type PercentChange = number | null;
export type PreviousSpecimenAt = string;
export type PreviousValue = number;
export type Lab1 = string;
export type Loinc2 = string;
export type Marker = string;
export type MeasurementQuality = string;
export type MedicalEvidence = string;
export type Observation = string;
export type PersonalPattern = string;
export type QualityFlags = string[];
export type ReferenceHigh1 = number | null;
export type ReferenceLow1 = number | null;
export type SourceExcerpt = string | null;
export type SourceIds = string[];
export type SourcePage = number | null;
export type SpecimenAt = string;
export type Unit3 = string;
export type Value2 = number;
export type Results = LabReportResult[];
export type ReviewStatus = string;
export type Sha2564 = string;
export type Sources1 = LabEvidenceSource[];
export type WorkspaceId23 = string;
export type OwnerId24 = string;
/**
 * @minItems 1
 * @maxItems 250
 */
export type Rows1 = [LabReviewRow, ...LabReviewRow[]];
export type WorkspaceId24 = string;
export type Confidence2 = number | null;
export type DeviceId = string | null;
export type Id20 = string;
export type IntervalEnd = string;
export type IntervalStart = string;
export type Metric4 = string;
export type NormalizationVersion = string;
export type OwnerId25 = string;
export type CapturedAt = string;
export type LocalDate = string | null;
export type MotionContext = string | null;
export type PhoneAppId = string | null;
export type PhoneRecordId = string | null;
export type RawPayloadRef = string | null;
export type SdkVersion = string;
export type SourcePluginId1 = string;
export type TzOffsetMinutes = number | null;
export type WriterBundleId = string | null;
export type SourceId2 = string;
export type Unit4 = string;
export type Value3 = number;
export type WorkspaceId25 = string;
export type Id21 = string;
export type Insights = Insight[];
export type Kind6 = "daily_briefing" | "weekly_summary" | "anomaly_explanation" | "intervention_proposal";
export type NarratorPluginId = string;
export type NarratorVersion = string;
export type OwnerId26 = string;
export type RenderedAt = string;
export type Rationale2 = string | null;
export type RequiresApproval = boolean;
export type Text3 = string;
export type SuggestedActions = SuggestedAction[];
export type Text4 = string;
export type WorkspaceId26 = string;
export type Annotations1 = Annotation[];
export type Metric5 = string;
export type OwnerId27 = string;
export type Points = [unknown, unknown][];
export type Unit5 = string;
export type WorkspaceId27 = string;
export type OwnerId28 = string;
export type RawPayloadId = string;
export type WorkspaceId28 = string;
export type CapturedAt1 = string;
export type Id22 = string;
export type Metric6 = string | null;
export type OwnerId29 = string;
export type RunId4 = string;
export type WorkspaceId29 = string;
export type Description2 = string | null;
export type Name3 = string;
export type ConfigSchema = string | null;
export type Consumes = string[];
export type Emits = string[];
export type Entrypoint = string;
export type Id23 = string;
export type Kind7 = "source" | "narrator" | "agent";
export type Language = "python" | "typescript";
export type Name4 = string;
export type Capabilities1 = PluginCapability[];
export type Network = boolean;
export type Secrets = string[];
export type Requires = string[];
export type SdkVersion1 = string;
export type AggregationScope =
  | (
      | "interval_component"
      | "device_day_total"
      | "provider_account_day_total"
      | "provider_reconciled_day_total"
      | "owner_all_source_day_total"
    )
  | null;
export type AuthRequired = boolean;
export type CredentialOwnership = "none" | "operator" | "owner" | "client";
export type Delivery = "polling" | "webhook" | "stream" | "client_push" | "manual_import";
export type DeliveryModes = ("polling" | "webhook" | "stream" | "client_push" | "manual_import")[];
export type IdentityPriority = (
  | "provider_subject_id"
  | "provider_object_id"
  | "source_record_uid"
  | "device_identity_link"
  | "device_external_id"
  | "client_generated_id"
  | "package_name"
  | "time_interval"
)[];
export type Metrics = string[];
export type PluginId2 = string;
export type RateLimitPerMinute = number | null;
export type RecordShape = ("sample" | "interval" | "session" | "daily_total" | "aggregate") | null;
export type SourceCapabilities = SourceCapability[];
export type Version1 = string;
export type Id24 = string;
export type OwnerId30 = string;
export type PayloadHash = string;
export type ReceivedAt = string;
export type SourceId3 = string;
export type WorkspaceId30 = string;
export type DisplayName = string;
export type Id25 = string;
export type Kind8 = "sensor" | "manual" | "computed" | "external_api";
export type OwnerId31 = string;
export type PluginId3 = string;
export type WorkspaceId31 = string;


/**
 * The policy layer's verdict on a proposal.
 */
export interface ActionDecision {
  decided_at: DecidedAt;
  decided_by: DecidedBy;
  decision: Decision;
  id: Id;
  owner_id?: OwnerId;
  proposal_id: ProposalId;
  rationale?: Rationale;
  workspace_id?: WorkspaceId;
}
/**
 * The result of executing an approved proposal.
 */
export interface ActionExecution {
  decision_id: DecisionId;
  error?: Error;
  executed_at: ExecutedAt;
  id: Id1;
  owner_id?: OwnerId1;
  proposal_id: ProposalId1;
  result?: Result;
  status: Status;
  workspace_id?: WorkspaceId1;
}
export interface Result {
  [k: string]: unknown;
}
/**
 * An action the agent wants to take. Every state mutation begins here.
 *
 * ``capability`` references the manifest-declared capability the
 * agent claims is sufficient to execute this action; the policy
 * layer cross-checks.
 */
export interface ActionProposal {
  action_kind: ActionKind;
  capability: Capability;
  id: Id2;
  owner_id?: OwnerId2;
  payload: Payload;
  proposed_at: ProposedAt;
  rationale: Rationale1;
  run_id: RunId;
  workspace_id?: WorkspaceId2;
}
export interface Payload {
  [k: string]: unknown;
}
/**
 * A persisted output of an agent run — narrative, chart, plan.
 */
export interface AgentArtifact {
  created_at: CreatedAt;
  id: Id3;
  kind: Kind;
  owner_id?: OwnerId3;
  payload: Payload1;
  run_id: RunId1;
  workspace_id?: WorkspaceId3;
}
export interface Payload1 {
  [k: string]: unknown;
}
/**
 * One event in the agent timeline.
 *
 * Streamed over Server-Sent Events to ``apps/web``'s agent activity
 * feed; persisted as the audit trail. The dashboard reads this
 * shape directly via the generated TS client.
 */
export interface AgentEvent {
  emitted_at: EmittedAt;
  id: Id4;
  kind: Kind1;
  owner_id?: OwnerId4;
  payload: Payload2;
  run_id?: RunId2;
  workspace_id?: WorkspaceId4;
}
export interface Payload2 {
  [k: string]: unknown;
}
/**
 * One execution of an agent. The aggregate root for the lifecycle.
 */
export interface AgentRun {
  ended_at?: EndedAt;
  id: Id5;
  owner_id?: OwnerId5;
  plugin_id: PluginId;
  started_at: StartedAt;
  status: Status1;
  trigger_kind: TriggerKind;
  trigger_metadata?: TriggerMetadata;
  workspace_id?: WorkspaceId5;
}
export interface TriggerMetadata {
  [k: string]: unknown;
}
/**
 * An agent's declared identity. Loaded from the plugin manifest.
 *
 * Process-level metadata, not user data — does not extend
 * :class:`WithOwnership`.
 */
export interface AgentSpec {
  capabilities: Capabilities;
  description: Description;
  name: Name;
  plugin_id: PluginId1;
  triggers: Triggers;
  version: Version;
}
/**
 * A point or range marker on a chart — anomaly, intervention, event.
 */
export interface Annotation {
  at: At;
  color?: Color;
  end?: End;
  kind: Kind2;
  text: Text;
}
/**
 * Declarative chart spec — what to render, not how.
 *
 * The web app maps this to whichever chart library is current
 * (Recharts/ECharts/Tremor); swapping the library is a ``apps/web``
 * job, not a contract change.
 */
export interface ChartSpec {
  aggregation?: Aggregation;
  annotations_enabled?: AnnotationsEnabled;
  chart_kind: ChartKind;
  metric: Metric;
  range_days?: RangeDays;
}
/**
 * One assertion inside a narrative, with optional evidence + uncertainty.
 */
export interface Claim {
  evidence?: Evidence;
  text: Text1;
  uncertainty?: Uncertainty | null;
}
/**
 * A pointer to a piece of evidence backing a claim.
 */
export interface EvidenceRef {
  kind: Kind3;
  ref: Ref;
}
/**
 * How sure the narrator is about a claim.
 */
export interface Uncertainty {
  confidence: Confidence;
  reason?: Reason;
}
/**
 * A competing explanation the engine already accounts for or flags.
 *
 * Mirrors the context-suppression rules in the detectors (workout-window HR
 * spikes, post-workout HRV drops, the sleep window) so a card can say *why* a
 * reading might not mean what it looks like.
 */
export interface Confounder {
  description: Description1;
  kind: Kind4;
  metric?: Metric1;
}
/**
 * Data sufficiency behind the finding — the ``gates.py`` verdict, surfaced.
 *
 * A finding is only emitted once its producer's sufficiency gate passed, so
 * ``is_sufficient`` is typically ``True``; ``note`` records the threshold that
 * was cleared (e.g. "≥14 observations over ≥7 days"). ``days_until_sufficient``
 * is only meaningful on the not-yet-analyzable path a future producer might
 * surface.
 */
export interface Coverage {
  days_until_sufficient?: DaysUntilSufficient;
  days_with_data?: DaysWithData;
  is_sufficient?: IsSufficient;
  note?: Note;
  observation_count?: ObservationCount;
}
/**
 * The change: current vs baseline.
 */
export interface Delta {
  absolute?: Absolute;
  direction?: Direction;
  pct?: Pct;
  unit?: Unit;
}
/**
 * A physical or logical device emitting samples for a Source.
 */
export interface Device {
  hardware_id?: HardwareId;
  id: Id6;
  model?: Model;
  name: Name1;
  owner_id?: OwnerId6;
  source_id: SourceId;
  workspace_id?: WorkspaceId6;
}
/**
 * How big the effect is, method-tagged so the UI can label it honestly.
 *
 * ``kind`` names the statistic (``z_score`` / ``spearman_rho`` /
 * ``slope_per_day`` / ``cohens_d`` …) so a reader never confuses a correlation
 * coefficient with a standardized mean difference. ``p_value`` rides alongside
 * the magnitude (significance ≠ size) rather than being a separate top-level
 * card field.
 */
export interface EffectSize {
  kind?: Kind5;
  label?: Label;
  p_value?: PValue;
  value?: Value;
}
/**
 * Machine hook linking ``next_question`` to the experiments surface.
 *
 * Deliberately speaks the ``/api/v2/experiments/candidates`` vocabulary
 * (metric pair + lever/outcome/verdict/protocol from the readiness classifier)
 * — the candidate shape the experiment engine already ranks, so nothing new is
 * invented here. The ``POST /api/v2/experiments`` create body renames the pair
 * to ``lever_metric_id`` / ``outcome_metric_id``: the values are identical, only
 * the field names differ, so the client maps ``lever`` → ``lever_metric_id`` and
 * ``outcome`` → ``outcome_metric_id`` when promoting a candidate.
 */
export interface ExperimentCandidateRef {
  lever?: Lever;
  metric_a: MetricA;
  metric_b: MetricB;
  outcome?: Outcome;
  required_days?: RequiredDays;
  suggested_protocol?: SuggestedProtocol;
  verdict?: Verdict;
}
/**
 * The versioned content model for one evidence-linked finding.
 *
 * ``claim`` / ``metric`` / ``schema_version`` are required; everything else is
 * optional so legacy or thin findings are represented without fabrication.
 */
export interface FindingCard {
  baseline_window?: WindowRef | null;
  claim: Claim1;
  confidence?: Confidence1;
  confounders?: Confounders;
  coverage?: Coverage | null;
  current_window?: WindowRef | null;
  delta?: Delta | null;
  effect_size?: EffectSize | null;
  finding_type?: FindingType;
  limitations?: Limitations;
  metric: Metric2;
  next_question?: NextQuestion | null;
  schema_version?: SchemaVersion;
  sources?: Sources;
}
/**
 * A time window a finding is measured over (current or baseline).
 */
export interface WindowRef {
  end?: End1;
  label?: Label1;
  n?: N;
  start?: Start;
}
/**
 * The flywheel field: prose + an optional promotable experiment candidate.
 */
export interface NextQuestion {
  experiment_candidate?: ExperimentCandidateRef | null;
  prose: Prose;
}
/**
 * Where the underlying data came from (provenance, at card granularity).
 */
export interface SourceRef {
  label?: Label2;
  source_plugin_id?: SourcePluginId;
}
export interface GeneticAnnotation {
  alternate: Alternate;
  alternate_copies: AlternateCopies;
  call_quality: CallQuality;
  category: Category;
  chromosome: Chromosome;
  conditions: Conditions;
  conflicting: Conflicting;
  depth: Depth;
  details_truncated: DetailsTruncated;
  gene: Gene;
  genotype: Genotype;
  genotype_quality: GenotypeQuality;
  hgvs: Hgvs;
  position: Position;
  reference: Reference;
  review_stars: ReviewStars;
  source_classification: SourceClassification;
  source_review_status: SourceReviewStatus;
  source_url: SourceUrl;
  variation_id: VariationId;
}
export interface GeneticDeletion {
  confirmation: Confirmation;
  owner_id?: OwnerId7;
  workspace_id?: WorkspaceId7;
}
export interface GeneticDeletionReceipt {
  deleted_reports: DeletedReports;
  id: Id7;
  owner_id?: OwnerId8;
  workspace_id?: WorkspaceId8;
}
export interface GeneticDocument {
  assembly: Assembly;
  created_at: CreatedAt1;
  file_name: FileName;
  id: Id8;
  original_retained: OriginalRetained;
  owner_id?: OwnerId9;
  sha256: Sha256;
  workspace_id?: WorkspaceId9;
}
export interface GeneticDocumentDetail {
  document: GeneticDocument;
  owner_id?: OwnerId10;
  report: GeneticReport;
  reports: Reports;
  workspace_id?: WorkspaceId11;
}
export interface GeneticReport {
  annotations: Annotations;
  assembly: Assembly1;
  assembly_in_file: AssemblyInFile;
  created_at: CreatedAt2;
  document_id: DocumentId;
  engine_version: EngineVersion;
  file_name: FileName1;
  id: Id9;
  input_counts: InputCounts;
  input_format: InputFormat;
  input_sha256: InputSha256;
  limitations: Limitations1;
  matched_annotations: MatchedAnnotations;
  matched_loci: MatchedLoci;
  omitted_annotations: OmittedAnnotations;
  owner_id?: OwnerId11;
  reference: GeneticReference;
  reference_mismatch_loci: ReferenceMismatchLoci;
  unmatched_loci: UnmatchedLoci;
  warnings: Warnings;
  workspace_id?: WorkspaceId10;
}
export interface InputCounts {
  [k: string]: number;
}
export interface GeneticReference {
  assembly: Assembly2;
  excluded_reference_records: ExcludedReferenceRecords;
  index_version: IndexVersion;
  installed_at: InstalledAt;
  record_count: RecordCount;
  release_date: ReleaseDate;
  sha256: Sha2561;
  source_url: SourceUrl1;
}
export interface GeneticReportVersion {
  created_at: CreatedAt3;
  engine_version: EngineVersion1;
  id: Id10;
  reference_release: ReferenceRelease;
}
export interface GeneticIndex {
  documents: Documents;
  next_cursor?: NextCursor;
  owner_id?: OwnerId12;
  workspace_id?: WorkspaceId12;
}
export interface GeneticReanalysis {
  confirmed?: Confirmed;
  owner_id?: OwnerId13;
  workspace_id?: WorkspaceId13;
}
export interface GeneticReferenceJob {
  assembly?: Assembly3;
  bytes_downloaded?: BytesDownloaded;
  message?: Message;
  records_indexed?: RecordsIndexed;
  started_at?: StartedAt1;
  state: State;
}
export interface GeneticReferenceStatus {
  job: GeneticReferenceJob;
  references: References;
}
export interface GeneticReferenceUpdate {
  assembly: Assembly4;
  confirmed?: Confirmed1;
  owner_id?: OwnerId14;
  workspace_id?: WorkspaceId14;
}
/**
 * One error captured during an IngestionRun. Append-only.
 */
export interface IngestionError {
  error_kind: ErrorKind;
  id: Id11;
  message: Message1;
  occurred_at: OccurredAt;
  owner_id?: OwnerId15;
  payload_ref?: PayloadRef;
  run_id: RunId3;
  workspace_id?: WorkspaceId15;
}
/**
 * One execution of a Source plugin pulling/receiving data.
 */
export interface IngestionRun {
  ended_at?: EndedAt1;
  errors_count?: ErrorsCount;
  id: Id12;
  measurements_count?: MeasurementsCount;
  owner_id?: OwnerId16;
  source_id: SourceId1;
  started_at: StartedAt2;
  status: Status2;
  workspace_id?: WorkspaceId16;
}
/**
 * A structured observation about the user's data.
 *
 * Severity matches the existing ``analysis.types.Severity`` literal so
 * the v1 statistical engine output round-trips cleanly into v2 narratives.
 */
export interface Insight {
  claims?: Claims;
  metric?: Metric3;
  severity?: Severity;
  summary: Summary;
}
export interface LabDocumentPage {
  method: Method;
  page: Page;
  text: Text2;
}
export interface LabEvidenceSource {
  accessed_on: AccessedOn;
  id: Id13;
  scope: Scope;
  title: Title;
  url: Url;
}
export interface LabImportCatalog {
  markers: Markers;
}
export interface LabImportMarker {
  loinc: Loinc;
  name: Name2;
  unit: Unit1;
}
export interface LabImportDeletion {
  confirmation: Confirmation1;
  delete_results?: DeleteResults;
  owner_id?: OwnerId17;
  workspace_id?: WorkspaceId17;
}
export interface LabImportDeletionPreview {
  explanation?: Explanation;
  file_name: FileName2;
  id: Id14;
  linked_result_count: LinkedResultCount;
  owner_id?: OwnerId18;
  workspace_id?: WorkspaceId18;
}
export interface LabImportDeletionReceipt {
  deleted_results: DeletedResults;
  id: Id15;
  owner_id?: OwnerId19;
  workspace_id?: WorkspaceId19;
}
export interface LabImportDraft {
  created_at: CreatedAt4;
  file_name: FileName3;
  id: Id16;
  owner_id?: OwnerId20;
  pages: Pages;
  rows: Rows;
  sha256: Sha2562;
  status: Status3;
  warnings: Warnings1;
  workspace_id?: WorkspaceId20;
}
export interface LabReviewRow {
  confirmed?: Confirmed2;
  lab?: Lab;
  loinc?: Loinc1;
  marker_name?: MarkerName;
  panel?: Panel;
  reference_high?: ReferenceHigh;
  reference_low?: ReferenceLow;
  row_id: RowId;
  specimen_datetime?: SpecimenDatetime;
  unit?: Unit2;
  value?: Value1;
}
export interface LabImportIndex {
  documents: Documents1;
  next_cursor?: NextCursor1;
  owner_id?: OwnerId21;
  workspace_id?: WorkspaceId21;
}
export interface LabImportIndexItem {
  committed_at: CommittedAt;
  created_at: CreatedAt5;
  file_name: FileName4;
  id: Id17;
  sha256: Sha2563;
}
export interface LabImportReceipt {
  id: Id18;
  inserted: Inserted;
  owner_id?: OwnerId22;
  report_url: ReportUrl;
  result_count: ResultCount;
  unchanged: Unchanged;
  updated: Updated;
  workspace_id?: WorkspaceId22;
}
export interface LabImportReport {
  file_name: FileName5;
  id: Id19;
  imported_at: ImportedAt;
  limitations: Limitations2;
  owner_id?: OwnerId23;
  report_version: ReportVersion;
  results: Results;
  review_status: ReviewStatus;
  sha256: Sha2564;
  sources: Sources1;
  workspace_id?: WorkspaceId23;
}
export interface LabReportResult {
  comparator: Comparator;
  comparison?: LabReportComparison | null;
  lab: Lab1;
  loinc: Loinc2;
  marker: Marker;
  measurement_quality: MeasurementQuality;
  medical_evidence: MedicalEvidence;
  observation: Observation;
  personal_pattern: PersonalPattern;
  quality_flags: QualityFlags;
  reference_high: ReferenceHigh1;
  reference_low: ReferenceLow1;
  source_excerpt: SourceExcerpt;
  source_ids: SourceIds;
  source_page: SourcePage;
  specimen_at: SpecimenAt;
  unit: Unit3;
  value: Value2;
}
export interface LabReportComparison {
  absolute_change: AbsoluteChange;
  method?: Method1;
  percent_change: PercentChange;
  previous_specimen_at: PreviousSpecimenAt;
  previous_value: PreviousValue;
}
export interface LabImportReview {
  owner_id?: OwnerId24;
  rows: Rows1;
  workspace_id?: WorkspaceId24;
}
/**
 * The canonical health measurement.
 *
 * Time-instant samples set ``interval_start == interval_end``.
 * Time-interval samples (sleep stages, workouts, ECG) set both.
 */
export interface Measurement {
  confidence?: Confidence2;
  device_id?: DeviceId;
  id?: Id20;
  interval_end: IntervalEnd;
  interval_start: IntervalStart;
  metric: Metric4;
  normalization_version?: NormalizationVersion;
  owner_id?: OwnerId25;
  provenance: Provenance;
  source_id: SourceId2;
  unit: Unit4;
  value: Value3;
  workspace_id?: WorkspaceId25;
}
/**
 * Always-attached "where did this come from" capsule.
 *
 * ``raw_payload_ref`` is opaque — typically a row id in
 * ``raw_ingestion_log`` so a future replay can reach the exact
 * bytes. Storage detail intentionally lives on the other side of
 * the storage port.
 *
 * ``tz_offset_minutes`` / ``motion_context`` are per-sample capture
 * context (Plan 2026-09-03, Eric's asks #4 + #5): the local UTC offset
 * at the sample's startDate (``HKMetadataKeyTimeZone`` or the device
 * offset) and the heart-rate motion context. The batch-level provenance
 * the ingest route builds carries neither; the normalizer copies it per
 * observation and fills what the wire sent. They persist inside the
 * ``canonical_observations.provenance`` JSONB — additive keys, no DDL.
 *
 * ``local_date`` is the day the phone gives an all-source day total. The total's
 * midnight alone does not name it: after a flight the same day has two midnights.
 *
 * ``phone_record_id`` / ``phone_app_id`` are set on what HealthSave for Android sends:
 * Health Connect's id of the record and the app that wrote it. Health Connect corrects
 * a record under the same id, so the id tells which stored value the new one replaces.
 */
export interface Provenance {
  captured_at: CapturedAt;
  local_date?: LocalDate;
  motion_context?: MotionContext;
  phone_app_id?: PhoneAppId;
  phone_record_id?: PhoneRecordId;
  raw_payload_ref?: RawPayloadRef;
  sdk_version: SdkVersion;
  source_plugin_id: SourcePluginId1;
  tz_offset_minutes?: TzOffsetMinutes;
  writer_bundle_id?: WriterBundleId;
}
/**
 * A streamable narrative — daily briefing, weekly summary, etc.
 *
 * The wire shape is the *persisted* form. Streaming chunks go over
 * SSE during render; once complete, the whole artifact is one row
 * in this shape. The dashboard's ``BriefingCard`` reads this.
 */
export interface NarrativeArtifact {
  id: Id21;
  insights?: Insights;
  kind: Kind6;
  narrator_plugin_id: NarratorPluginId;
  narrator_version: NarratorVersion;
  owner_id?: OwnerId26;
  rendered_at: RenderedAt;
  suggested_actions?: SuggestedActions;
  text: Text4;
  workspace_id?: WorkspaceId26;
}
/**
 * A user-visible suggestion. Defaults to requiring approval —
 * suggestions are advisory, not auto-actuated.
 */
export interface SuggestedAction {
  rationale?: Rationale2;
  requires_approval?: RequiresApproval;
  text: Text3;
}
/**
 * A composed UI card — chart + briefing inline.
 *
 * The load-bearing primitive of the agent-platform UX: chart and
 * its narrative ship in one HTTP/SSE response, not two requests.
 */
export interface NarrativeCard {
  chart: ChartSpec;
  narrative?: NarrativeArtifact | null;
  series?: SeriesResponse | null;
}
/**
 * Time-series data for a chart, plus annotations.
 *
 * ``points`` is ``(timestamp, value)`` pairs — typed as a list of
 * two-element tuples so the TS codegen produces a sensible
 * ``[string, number][]`` rather than an opaque object.
 */
export interface SeriesResponse {
  annotations?: Annotations1;
  metric: Metric5;
  owner_id?: OwnerId27;
  points: Points;
  unit: Unit5;
  workspace_id?: WorkspaceId27;
}
/**
 * One canonical sample after a Source plugin has parsed it.
 *
 * Wraps a :class:`Measurement` and pins the raw payload it derives
 * from. The split lets us evolve normalization independently of the
 * canonical wire shape.
 */
export interface NormalizedMeasurement {
  measurement: Measurement;
  owner_id?: OwnerId28;
  raw_payload_id: RawPayloadId;
  workspace_id?: WorkspaceId28;
}
/**
 * What the agent observed during a run. Append-only.
 *
 * Findings are intentionally a free-form ``dict`` to keep the
 * contract stable across narrators evolving their statistical
 * output shape.
 */
export interface Observation1 {
  captured_at: CapturedAt1;
  findings: Findings;
  id: Id22;
  metric?: Metric6;
  owner_id?: OwnerId29;
  run_id: RunId4;
  workspace_id?: WorkspaceId29;
}
export interface Findings {
  [k: string]: unknown;
}
/**
 * A capability a plugin declares it needs.
 *
 * Capabilities use the ``read:<scope>`` / ``write:<scope>`` form
 * (e.g. ``read:hrv``, ``write:notifications``) so the policy layer
 * can match on prefix.
 */
export interface PluginCapability {
  description?: Description2;
  name: Name3;
}
/**
 * Every plugin's plugin.yaml validates against this.
 *
 * ``sdk_version`` is the SDK version range the plugin targets
 * (semver, e.g. ``">=0.1,<0.2"``). The loader rejects plugins
 * whose declared range doesn't include the running core SDK.
 * Adding this from day one means we can evolve the SDK contract
 * without silently breaking community plugins.
 */
export interface PluginManifest {
  config_schema?: ConfigSchema;
  consumes?: Consumes;
  emits?: Emits;
  entrypoint: Entrypoint;
  id: Id23;
  kind: Kind7;
  language?: Language;
  name: Name4;
  permissions?: PluginPermissions;
  requires?: Requires;
  sdk_version: SdkVersion1;
  source_capabilities?: SourceCapabilities;
  version: Version1;
}
/**
 * Runtime permissions a plugin requests.
 */
export interface PluginPermissions {
  capabilities?: Capabilities1;
  network?: Network;
  secrets?: Secrets;
}
/**
 * What a Source plugin claims it can produce.
 *
 * Declared in the plugin manifest; used by the ingestion runtime
 * for scheduling and by the dashboard for "available sources" UI.
 */
export interface SourceCapability {
  aggregation_scope?: AggregationScope;
  auth_required?: AuthRequired;
  credential_ownership?: CredentialOwnership;
  delivery: Delivery;
  delivery_modes?: DeliveryModes;
  identity_priority?: IdentityPriority;
  metrics: Metrics;
  plugin_id: PluginId2;
  rate_limit_per_minute?: RateLimitPerMinute;
  record_shape?: RecordShape;
}
/**
 * Runtime permissions a plugin requests.
 */
export interface PluginPermissions1 {
  capabilities?: Capabilities1;
  network?: Network;
  secrets?: Secrets;
}
/**
 * A payload as the source plugin received it, pre-normalization.
 *
 * Persisted before parsing so we can replay against new normalization
 * code without re-fetching. ``payload_hash`` is sha256 of the canonical
 * JSON form for dedup + idempotency.
 */
export interface RawSourcePayload {
  id: Id24;
  owner_id?: OwnerId30;
  payload: Payload3;
  payload_hash: PayloadHash;
  received_at: ReceivedAt;
  source_id: SourceId3;
  workspace_id?: WorkspaceId30;
}
export interface Payload3 {
  [k: string]: unknown;
}
/**
 * A source of health data — Apple HealthKit, Oura, manual log, etc.
 */
export interface Source {
  display_name: DisplayName;
  id: Id25;
  kind: Kind8;
  owner_id?: OwnerId31;
  plugin_id: PluginId3;
  workspace_id?: WorkspaceId31;
}
