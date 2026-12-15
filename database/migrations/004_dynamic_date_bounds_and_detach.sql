-- 004: remove the hard-coded 2026 upper bound on dates of birth (a time bomb from 001),
-- and allow the 'detach' audit action used by the record split endpoint. Additive:
-- every existing row already satisfies the new constraints.

-- Upper bounds move with the calendar. One day of slack covers the application and the
-- database disagreeing about "today" across time zones around midnight.
-- (A CHECK may only use the row's own columns plus stable functions; CURRENT_DATE is
-- evaluated at INSERT/UPDATE time, which is exactly the intent.)
ALTER TABLE normalized_records
    DROP CONSTRAINT IF EXISTS normalized_records_dob_check,
    DROP CONSTRAINT IF EXISTS normalized_records_birth_year_check,
    ADD CONSTRAINT normalized_records_dob_check
        CHECK (dob >= DATE '1900-01-01' AND dob <= CURRENT_DATE + 1),
    ADD CONSTRAINT normalized_records_birth_year_check
        CHECK (birth_year >= 1900 AND birth_year <= EXTRACT(YEAR FROM CURRENT_DATE + 1));

ALTER TABLE audit_events
    DROP CONSTRAINT IF EXISTS audit_events_action_check,
    ADD CONSTRAINT audit_events_action_check CHECK (action IN
        ('create', 'attach', 'merge', 'review_accept', 'review_reject', 'bulk_load', 'detach'));
