from src.blocking.candidates import candidate_pairs
from src.blocking.keys import blocking_keys


def test_swapped_name_duplicate_is_retrieved(rec):
    a = rec("R0000001", name="Raj Kumar", phone=None, pincode=None, insurance=None)
    b = rec("R0000002", name="Kumar Raj", phone=None, pincode=None, insurance=None,
            dob="15/06/1987", formats=("%d/%m/%Y",))
    pairs, _ = candidate_pairs({a.record_id: a, b.record_id: b})
    assert list(zip(pairs["a"], pairs["b"], strict=True)) == [("R0000001", "R0000002")]


def test_missing_fields_emit_no_keys(rec):
    r = rec(name=None, dob=None, phone=None, pincode=None, insurance=None, address=None)
    assert blocking_keys(r) == []


def test_block_cap_skips_oversized_blocks(rec):
    recs = {f"R{i:07d}": rec(f"R{i:07d}", name=f"Person{i} X", dob=None, pincode=None, insurance=None)
            for i in range(1, 6)}  # all share one phone
    pairs, stats = candidate_pairs(recs, caps={"phone": 3})
    assert len(pairs) == 0 and stats["oversized_blocks"] >= 1
    pairs, _ = candidate_pairs(recs, caps={"phone": 10})
    assert len(pairs) == 10  # C(5, 2)


def test_unrelated_records_are_not_candidates(rec):
    a = rec("R0000001", name="Anjali Gupta", dob="1990-01-02", phone="9000000001", pincode="110001",
            insurance="111101")
    b = rec("R0000002", name="Sourav Banerjee", dob="1955-03-04", phone="9000000002", pincode="700001",
            insurance="222201")
    pairs, _ = candidate_pairs({a.record_id: a, b.record_id: b})
    assert pairs.empty
