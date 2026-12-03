from congty.engine_parts import (compose_prompt, idea_text, load_context, parse_ideas,
                                 save_context, split_script, title_from_story, write_script)


def test_split_script_parts_and_posting(tmp_path):
    text = ("Mở đầu thừa\n## Phần 1\nMột.\n### chú thích\nvẫn phần 1\n\n## **Phần 2**\nHai.\n"
            "## Phần 3\n\n## Đăng bài\n- Tiêu đề: X\n")
    s = split_script(text)
    assert s.parts == ["Một.\n### chú thích\nvẫn phần 1", "Hai."]
    assert s.dang_bai == "- Tiêu đề: X"
    (tmp_path / "kich_ban").mkdir()
    (tmp_path / "kich_ban" / "phan_09.md").write_text("cũ", encoding="utf-8")
    write_script(tmp_path, s)
    assert sorted(p.name for p in (tmp_path / "kich_ban").iterdir()) == ["phan_01.md", "phan_02.md"]
    assert (tmp_path / "dang_bai.md").read_text(encoding="utf-8").startswith("## Đăng bài")


def test_split_script_no_parts():
    assert split_script("Không có gì").parts == []


def test_parse_ideas_and_idea_text():
    text = "1. **A**\n   - Tóm tắt: a\n2. **B**\n   - Tóm tắt: b\n"
    assert parse_ideas(text) == ["1. **A**\n   - Tóm tắt: a", "2. **B**\n   - Tóm tắt: b"]
    assert idea_text(text, 2).startswith("2. **B**")
    assert idea_text(text, 5) is None and idea_text(text, None) is None


def test_title_from_story():
    assert title_from_story("\n# Ngôi nhà\n\nabc") == "Ngôi nhà"
    assert title_from_story("") is None


def test_context_roundtrip_and_bad_file(tmp_path):
    ctx = load_context(tmp_path)
    assert ctx["chosen_index"] is None and ctx["excluded"] == []
    ctx["chosen_index"] = 3
    ctx["history"]["content"] = ["sửa hook"]
    save_context(tmp_path, ctx)
    assert load_context(tmp_path)["chosen_index"] == 3
    (tmp_path / "_ngu_canh.json").write_text("{hỏng", encoding="utf-8")
    assert load_context(tmp_path)["history"] == {}


def test_compose_prompt_order():
    p = compose_prompt("PROMPT", "YC", past_titles=["T1"], excluded=["I1"],
                       earlier=[("Truyện", "TRUYEN")], next_instructions="HD", feedback="FB")
    order = ["PROMPT", "## Yêu cầu\nYC", "Truyện đã làm, không trùng đề tài:", "Không dùng lại ý tưởng:",
             "## Truyện\nTRUYEN", "## Hướng dẫn của trưởng nhóm\nHD", "## Cần sửa\nFB"]
    idx = [p.index(x) for x in order]
    assert idx == sorted(idx)
    assert "Truyện đã làm" not in compose_prompt("P", "YC")


def test_save_context_retries_windows_permission_error(tmp_path, monkeypatch):
    """Windows: os.replace lỗi PermissionError khi luồng khác đang đọc _ngu_canh.json."""
    from congty import engine_parts
    real = engine_parts.os.replace
    calls = {"n": 0}

    def flaky(a, b):
        calls["n"] += 1
        if calls["n"] <= 2:
            raise PermissionError(13, "đang bị đọc")
        return real(a, b)
    monkeypatch.setattr(engine_parts.os, "replace", flaky)
    monkeypatch.setattr(engine_parts.time, "sleep", lambda s: None)
    ctx = load_context(tmp_path)
    ctx["title"] = "Ma"
    save_context(tmp_path, ctx)
    assert calls["n"] == 3 and load_context(tmp_path)["title"] == "Ma"


def test_save_context_gives_up_after_10_tries(tmp_path, monkeypatch):
    import pytest
    from congty import engine_parts
    calls = {"n": 0}
    sleeps = []

    def always(a, b):
        calls["n"] += 1
        raise PermissionError(13, "khóa mãi")
    monkeypatch.setattr(engine_parts.os, "replace", always)
    monkeypatch.setattr(engine_parts.time, "sleep", sleeps.append)
    with pytest.raises(PermissionError):
        save_context(tmp_path, load_context(tmp_path))
    assert calls["n"] == 10 and sleeps and all(s == 0.05 for s in sleeps)
