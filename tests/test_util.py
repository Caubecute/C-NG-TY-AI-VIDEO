from congty.util import extract_json, slugify


def test_slugify_vietnamese():
    assert slugify("Ngôi nhà số 13: Lời nguyền!") == "ngoi-nha-so-13-loi-nguyen"
    assert slugify("Đêm đỏ") == "dem-do"
    assert slugify("!!!") == "truyen"


def test_slugify_max_len():
    s = slugify("a" * 100, max_len=10)
    assert s == "a" * 10
    assert not slugify("ab cd ef", max_len=3).endswith("-")


def test_extract_json_fenced_and_prose():
    assert extract_json('Đây:\n```json\n{"verdict":"accept"}\n```\nxong') == {"verdict": "accept"}
    assert extract_json("không có") is None


def test_extract_json_skips_invalid_braces():
    assert extract_json('{oops} then {"a": {"b": 1}}') == {"a": {"b": 1}}
