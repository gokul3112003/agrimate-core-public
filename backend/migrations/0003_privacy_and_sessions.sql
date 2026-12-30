-- 0003: server-side sessions, consent records, a security audit log and the
-- one-year retention hold kept after an account is erased (ADR-0011).

-- One row per sign-in. The JWT carries the id (sid); a token whose row is
-- revoked, expired or idle too long is refused (ASVS 5.0 7.4.1, 7.3.1, 7.3.2).
-- Deleting the user deletes its sessions, so every token dies with the account (7.4.2).
CREATE TABLE sessions (
    id UUID PRIMARY KEY,                       -- crypto.randomUUID() in the API
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_seen_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    -- When the holder last proved they have the phone (sign-in or a fresh code).
    -- Export, erasure and signing other devices out need it to be recent (ASVS 5.0 7.5.2).
    authenticated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
    revoked_at TIMESTAMP WITH TIME ZONE,
    revoked_reason VARCHAR(20)                 -- sign_out, sign_out_all, replaced, idle
);
CREATE INDEX idx_sessions_user_live ON sessions(user_id, created_at DESC) WHERE revoked_at IS NULL;

-- Proof that the privacy notice was shown and accepted (DPDP Act 2023 s.6(10)).
-- Withdrawal is account erasure: the service cannot run without a phone number.
CREATE TABLE consents (
    id BIGSERIAL PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    notice_version VARCHAR(20) NOT NULL,
    adult_confirmed BOOLEAN NOT NULL,
    given_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (user_id, notice_version)
);

-- Security events (sign-in, sign-out, export, erasure). No phone numbers, no
-- request bodies. No foreign key: the record must outlive the account
-- (DPDP Rules 2025 r.6(1)(e): keep logs one year).
CREATE TABLE audit_events (
    id BIGSERIAL PRIMARY KEY,
    occurred_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    event VARCHAR(40) NOT NULL,
    user_id UUID,
    session_id UUID,
    request_id VARCHAR(64),
    detail JSONB NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX idx_audit_events_time ON audit_events(occurred_at);
CREATE INDEX idx_audit_events_user ON audit_events(user_id, occurred_at DESC);

-- What an erased account held, sealed for the minimum period DPDP Rules 2025
-- r.8(3) requires (one year from processing), then deleted by `npm run purge`.
-- No API route reads this table.
CREATE TABLE retention_holds (
    id BIGSERIAL PRIMARY KEY,
    user_ref UUID NOT NULL,
    reason VARCHAR(40) NOT NULL,
    snapshot JSONB NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    erase_after TIMESTAMP WITH TIME ZONE NOT NULL
);
CREATE INDEX idx_retention_holds_erase_after ON retention_holds(erase_after);

CREATE INDEX idx_otp_challenges_created ON otp_challenges(created_at);
