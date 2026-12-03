import pytest

from apps.core.phone import mask, normalize_phone


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("0712345678", "254712345678"),
        ("0712 345 678", "254712345678"),
        ("0712-345-678", "254712345678"),
        ("(0712) 345 678", "254712345678"),
        ("712345678", "254712345678"),
        ("+254712345678", "254712345678"),
        ("+254 712 345 678", "254712345678"),
        ("254712345678", "254712345678"),
        ("0110123456", "254110123456"),
        ("110123456", "254110123456"),
        ("+254 110 123 456", "254110123456"),
        (" 0712345678 ", "254712345678"),
    ],
)
def test_valid_numbers_normalise_to_254(raw, expected):
    assert normalize_phone(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "   ",
        "071234567",  # too short
        "07123456789",  # too long
        "0212345678",  # landline prefix
        "0812345678",
        "+255712345678",  # Tanzania
        "2540712345678",
        "++254712345678",
        "0712 345 67a",
        "07\u06612345678",  # non-ASCII digit
        "254 7123456789",
        None,
        712345678,
    ],
)
def test_invalid_numbers_are_rejected(raw):
    assert normalize_phone(raw) is None


def test_mask_hides_the_middle_digits():
    assert mask("254712345678") == "2547****678"
    assert mask("1234") == "****"
    assert mask("") == ""
    assert mask(None) == ""
