from raman.core.exclusion_log import HEADER, migrate_rows, needs_migration

OLD_HEADER = ["timestamp", "cell_id", "x_px", "y_px", "area_px", "action"]


def test_header_has_provenance_columns():
    assert HEADER[:6] == OLD_HEADER              # backward-compatible prefix
    assert "was_measured" in HEADER and "excl_reason" in HEADER and "user" in HEADER
    # 2026-09-28: WHICH ARM of the debris rule removed the object. Last, so every earlier column keeps
    # its index and a log written before it exists is padded rather than re-read (see the tests below).
    assert HEADER[-1] == "debris_arm"


def test_a_log_written_before_the_ARM_column_is_padded_not_reinterpreted():
    """The 9-column log every existing session carries. Its rows keep every value they had, in the same
    columns, and gain an EMPTY arm -- "not recorded", which is the truth about a verdict written before
    the label was carried. A migration that shifted them, or that guessed an arm, would rewrite an audit
    trail."""
    nine = [HEADER[:9],
            ["2026-07-07T10:00:00", "5", "1.0", "2.0", "10", "excluded_debris", "debris", "true", "bob"]]
    out = migrate_rows(nine)
    assert out[0] == HEADER
    assert out[1] == ["2026-07-07T10:00:00", "5", "1.0", "2.0", "10", "excluded_debris", "debris",
                      "true", "bob", ""], out[1]


def test_migrate_old_log_pads_rows_without_data_loss():
    old = [OLD_HEADER,
           ["2026-07-07T10:00:00", "5", "1.0", "2.0", "10", "excluded"],
           ["2026-07-07T10:01:00", "6", "3.0", "4.0", "12", "restored"]]
    out = migrate_rows(old)
    assert out[0] == HEADER
    assert len(out) == 3
    # original 6 values preserved, padded to the header's width with blanks
    assert out[1] == (["2026-07-07T10:00:00", "5", "1.0", "2.0", "10", "excluded"]
                      + [""] * (len(HEADER) - 6))
    assert out[2][:6] == old[2][:6] and len(out[2]) == len(HEADER)


def test_migrate_current_log_is_idempotent():
    cur = [HEADER,
           ["2026-07-07T10:00:00", "5", "1.0", "2.0", "10", "excluded",
            "manual", "true", "alice", "bright"]]
    assert migrate_rows(cur) == cur
    assert needs_migration(cur) is False


def test_migrate_empty_and_header_only():
    assert migrate_rows([]) == [HEADER]
    assert migrate_rows([OLD_HEADER]) == [HEADER]
    assert needs_migration([]) is True
    assert needs_migration([OLD_HEADER]) is True


def test_overwide_row_is_truncated():
    over = [HEADER, ["t", "1", "2", "3", "4", "a", "manual", "true", "u", "dark", "EXTRA"]]
    out = migrate_rows(over)
    assert len(out[1]) == len(HEADER) and out[1][-1] == "dark"
