from raman.core.exclusion_log import HEADER, migrate_rows, needs_migration

OLD_HEADER = ["timestamp", "cell_id", "x_px", "y_px", "area_px", "action"]


def test_header_has_provenance_columns():
    assert HEADER[:6] == OLD_HEADER              # backward-compatible prefix
    assert "was_measured" in HEADER and "excl_reason" in HEADER and "user" in HEADER


def test_migrate_old_log_pads_rows_without_data_loss():
    old = [OLD_HEADER,
           ["2026-07-07T10:00:00", "5", "1.0", "2.0", "10", "excluded"],
           ["2026-07-07T10:01:00", "6", "3.0", "4.0", "12", "restored"]]
    out = migrate_rows(old)
    assert out[0] == HEADER
    assert len(out) == 3
    # original 6 values preserved, padded to 9 with blanks
    assert out[1] == ["2026-07-07T10:00:00", "5", "1.0", "2.0", "10",
                      "excluded", "", "", ""]
    assert out[2][:6] == old[2][:6] and len(out[2]) == len(HEADER)


def test_migrate_current_log_is_idempotent():
    cur = [HEADER,
           ["2026-07-07T10:00:00", "5", "1.0", "2.0", "10", "excluded",
            "manual", "true", "alice"]]
    assert migrate_rows(cur) == cur
    assert needs_migration(cur) is False


def test_migrate_empty_and_header_only():
    assert migrate_rows([]) == [HEADER]
    assert migrate_rows([OLD_HEADER]) == [HEADER]
    assert needs_migration([]) is True
    assert needs_migration([OLD_HEADER]) is True


def test_overwide_row_is_truncated():
    over = [HEADER, ["t", "1", "2", "3", "4", "a", "manual", "true", "u", "EXTRA"]]
    out = migrate_rows(over)
    assert len(out[1]) == len(HEADER) and out[1][-1] == "u"
