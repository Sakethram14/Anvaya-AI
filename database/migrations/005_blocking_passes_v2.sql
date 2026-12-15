-- 005: two new blocking passes in v2 (B8 init_surname, B9 email). The key_type CHECK is a
-- deliberate allow-list, so a new pass is a one-line, additive migration.
ALTER TABLE blocking_keys
    DROP CONSTRAINT IF EXISTS blocking_keys_key_type_check,
    ADD CONSTRAINT blocking_keys_key_type_check CHECK (key_type IN
        ('phone', 'phon_year', 'dob_init', 'ins', 'pin_phon', 'name_pair', 'init_surname', 'email'));
