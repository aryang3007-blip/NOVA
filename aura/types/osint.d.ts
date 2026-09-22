/**
 * AURA OSINT — data model declarations (Deliverable 4).
 * Consumed by js/osint.js via JSDoc; no build step, no emit.
 */

export type OsintTargetClass = 'self_audit' | 'entity_infra' | 'claim_verify';
export type OsintTargetType =
  | 'domain' | 'ip' | 'cidr' | 'asn' | 'email' | 'handle'
  | 'url' | 'image_ref' | 'claim_text' | 'secret';
export type OsintRunState =
  | 'created' | 'queued' | 'running' | 'partial'
  | 'done' | 'failed' | 'cancelled' | 'refused';
export type OsintLabel = 'unverified' | 'probable' | 'confirmed' | 'refuted';
export type OsintContact = 'none' | 'light' | 'active';
export type OsintEntityType =
  | 'domain' | 'subdomain' | 'ip' | 'cidr' | 'asn' | 'email'
  | 'handle' | 'organization' | 'registrar' | 'nameserver' | 'mx_host'
  | 'certificate' | 'url' | 'image' | 'claim' | 'threat_actor_ref';
export type OsintAuditKind =
  | 'run' | 'refusal' | 'export' | 'av' | 'quarantine' | 'source' | 'retention';

export interface OsintBanner {
  targetClass: OsintTargetClass;
  target: string;
  targetType: OsintTargetType;
  depth: 'scan' | 'deep';
  activeAuthorized: boolean;
  ownershipAsserted: boolean;
  runId: string;
}

export interface OsintEvidence {
  id: string;
  runId: string;
  source: string;
  observed_at: number;
  raw_ref: string;
  normalized_value: string;
  entity_id: string;
  confidence: number;
  derivation: string[];
  value?: string;
  attributes?: Record<string, unknown>;
}

export interface OsintFinding {
  id: string;
  runId: string;
  label: OsintLabel;
  title: string;
  detail: string;
  entityIds: string[];
  evidenceIds: string[];
  observedAt: number;
  evidence?: OsintEvidence[];
}

export interface OsintEntity {
  id: string;
  runId: string;
  type: OsintEntityType;
  key: string;
  display: string;
  attributes: Record<string, string>;
  evidenceIds: string[];
}

export interface OsintLink {
  runId: string;
  fromEntity: string;
  toEntity: string;
  relation: string;
  weight: number;
  evidenceId: string;
}

export interface OsintSource {
  id: string;
  name: string;
  classes: OsintTargetClass[];
  kind: 'api' | 'direct_fetch' | 'technique' | 'local';
  contact: OsintContact;
  auth: 'none' | 'api_key' | 'token';
  hasCredential: boolean;
  enabled: boolean;
  breaker: 'closed' | 'open' | 'half_open';
  quotaLeft: number | null;
  legalNotes: string;
  authoritative: boolean;
}
