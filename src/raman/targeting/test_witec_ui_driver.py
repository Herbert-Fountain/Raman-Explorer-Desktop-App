"""Unit tests for the hardware-INDEPENDENT helpers in witec_ui_driver.py.

The WITec UIA driver is on the active acquisition branch and had no tests, yet its pure parse/format
helpers sit directly on the scientific-data path: _parse_float feeds get_software_z()/get_sample_xy(),
which set z_start and the Z safety window in acquire_cli.run_acquisition. A locale mis-parse there is a
silent 1000x coordinate error. These tests need no instrument.
"""
from raman.targeting import witec_ui_driver as d


class TestParseFloat:
    def test_period_decimal(self):
        assert d._parse_float("66.09") == 66.09
        assert d._parse_float("0.000") == 0.0
        assert d._parse_float("-636.1") == -636.1

    def test_comma_decimal_is_not_a_1000x_thousands_strip(self):
        # THE regression: a German-locale coordinate '66,09' µm must be 66.09, NOT 6609.0.
        assert d._parse_float("66,09") == 66.09
        assert d._parse_float("0,000") == 0.0
        assert d._parse_float("-636,1") == -636.1

    def test_both_separators_rightmost_is_decimal(self):
        assert d._parse_float("1,234.56") == 1234.56     # US: comma groups thousands
        assert d._parse_float("1.234,56") == 1234.56     # EU: comma is the decimal

    def test_multiple_commas_are_thousands_groups(self):
        assert d._parse_float("1,234,567") == 1234567.0

    def test_none_and_empty_and_garbage(self):
        assert d._parse_float(None) is None
        assert d._parse_float("") is None
        assert d._parse_float("   ") is None
        assert d._parse_float("n/a") is None

    def test_embedded_number_is_extracted(self):
        assert d._parse_float("z = 12.5 um") == 12.5

    def test_plain_integer_string(self):
        assert d._parse_float("12") == 12.0


class TestFmt:
    def test_bool_maps_to_1_0(self):
        assert d._fmt(True) == "1"
        assert d._fmt(False) == "0"

    def test_int_stays_integer_looking(self):
        assert d._fmt(5) == "5"

    def test_float_trims_integer_valued(self):
        assert d._fmt(66.0) == "66"
        assert d._fmt(66.09) == "66.09"

    def test_str_passthrough(self):
        assert d._fmt("hello") == "hello"
