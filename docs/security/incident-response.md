# Incident response

Use this runbook for a suspected breach of personal data or a security incident. It has not been
drilled yet (gap G6). Run one tabletop drill before real farmers' data is held.

## Clocks that start when you notice

| Who | What | When | Source |
|---|---|---|---|
| CERT-In | Report the incident if it is one of the listed types: data breach or leak, unauthorised access, compromise of a server or application, and others. | **Within 6 hours** of noticing it or being told of it | CERT-In Directions of 28 Apr 2022, direction (ii) |
| Every affected farmer | What happened, the likely consequences, what we are doing, what they can do, and whom to contact. Send it through their account or by SMS. | **Without delay** | DPDP Rules 2025 r.7(1); applies from 13 May 2027 |
| Data Protection Board | First, a short report: the nature, extent, timing, location and likely impact of the breach. | **Without delay** | r.7(2)(a) |
| Data Protection Board | Then, a detailed report: facts, cause, what was done, and the report of the notice sent to farmers. | **Within 72 hours** of noticing, unless the Board allows longer | r.7(2)(b) |

Before 13 May 2027, the CERT-In clock applies to every incident. Even so, follow the farmer and
Board steps too: that is the standard the pilot is held to.

## Steps

1. **Contain.** Pick the actions that match the incident:
   - **One account:** run
     `UPDATE sessions SET revoked_at = now(), revoked_reason = 'incident' WHERE user_id = '<id>' AND revoked_at IS NULL;`
   - **Every session:** rotate `JWT_SECRET` and restart the API. Every token becomes invalid at once.
   - **Leaked `OTP_PEPPER`:** rotate it. Open codes stop working, and phone pseudonyms in old events
     no longer match new ones.
   - **Abused SMS:** set `SMS_PROVIDER` empty. The API then answers 503 to sign-in, and nobody is
     charged for SMS.
   - **Abused ML service:** take it off the network.
2. **Preserve evidence.** Don't run the purge job until the investigation ends. Export these:
   - from `audit_events`, every row since the suspected start;
   - host logs: API stdout, the reverse proxy and the database.
   Timestamps are UTC. The host clock must be synced to NIC or NPL NTP.
3. **Assess.** Answer four questions:
   - Whose data was affected?
   - Which items: phone numbers, listings, orders?
   - From when to when?
   - Was it read, changed or deleted?
   Use the `user` and `session` fields in the `[SECURITY]` lines, and the request ids in the access
   log.
4. **Notify,** using the table above. The grievance officer named in `GRIEVANCE_OFFICER_NAME` sends
   the farmer notices.
5. **Fix and verify.** Add a test that reproduces the cause. Record the incident and its timeline in
   `docs/` without personal data.
6. **Review** within 2 weeks: what detection missed, and which gap in `docs/security/README.md` this
   closes or opens.

## Before go-live (owner)

- Register a point of contact with CERT-In.
- Write down who is on call, how to reach them, and who sends the farmer notice.
- Make sure host logs are kept 180 days in India, and the clock syncs to NIC or NPL NTP.
