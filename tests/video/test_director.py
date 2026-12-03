from congty.plugins.video.director import Direction, parse_direction

V = "vi-VN-HoaiMyNeural"


def test_invalid_falls_back():
    d = parse_direction('{"voice":"en-US-Aria","rate":"fast","mood":"Tối"}', V)
    assert d == Direction(V, "+0%", "tối")


def test_valid_kept():
    d = parse_direction('{"voice":"vi-VN-NamMinhNeural","rate":"-10%","mood":"vui"}', V)
    assert d == Direction("vi-VN-NamMinhNeural", "-10%", "vui")


def test_no_json_defaults():
    assert parse_direction("không có json", V) == Direction(V, "+0%", "bất kỳ")


def test_wrapped_in_fence_and_empty_mood():
    d = parse_direction('```json\n{"voice":"vi-VN-X","rate":"+5%","mood":"  "}\n```', V)
    assert d == Direction("vi-VN-X", "+5%", "bất kỳ")


def test_non_string_values():
    assert parse_direction('{"voice":3,"rate":5,"mood":null}', V) == Direction(V, "+0%", "bất kỳ")


def test_rate_with_trailing_newline_rejected():
    d = parse_direction('{"voice":"vi-VN-X","rate":"+5%\\n","mood":"vui"}', V)
    assert d == Direction("vi-VN-X", "+0%", "vui")


def test_parse_direction_music():
    assert parse_direction('{"music":"  Rùng Rợn "}', V).music == "rùng rợn"
    assert parse_direction('{"music":""}', V).music == "bất kỳ"
    assert parse_direction('{"music":5}', V).music == "bất kỳ"
    assert parse_direction('{"mood":"x"}', V).music == "bất kỳ"
    assert parse_direction("không json", V).music == "bất kỳ"
