from congty.lock import EngineLock


def test_second_lock_attempt_fails_while_first_held(tmp_path):
    path = tmp_path / "congty.lock"
    a, b = EngineLock(path), EngineLock(path)
    assert a.try_acquire() is True
    assert b.try_acquire() is False
    a.release()
    assert b.try_acquire() is True
    b.release()
    b.release()  # nhả hai lần không lỗi


def test_lock_creates_missing_parent(tmp_path):
    lk = EngineLock(tmp_path / "moi" / "congty.lock")
    assert lk.try_acquire()
    lk.release()
