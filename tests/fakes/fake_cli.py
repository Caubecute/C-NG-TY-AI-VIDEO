"""CLI giả cho test runner. Hành vi theo biến môi trường FAKE_MODE."""
import os
import sys
import time

sys.stdin.reconfigure(encoding="utf-8")
sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")

mode = os.environ.get("FAKE_MODE", "echo")
data = sys.stdin.read()

if mode == "echo":
    print("OUT: " + data.splitlines()[0] if data else "OUT: ")
elif mode == "limit":
    print("usage limit reached, try again at 23:59")
    sys.exit(1)
elif mode == "fail":
    print("boom", file=sys.stderr)
    sys.exit(2)
elif mode == "quota_ok":
    # truyện dài (>= 300 ký tự) có chữ quota: không phải báo hết hạn mức
    print("Truyện về quota và rate limit của làng. " + "Ngày xưa ở làng có một ông lão. " * 12)
elif mode == "limit_stdout_ok":
    print("You've hit your limit · resets 3pm")
elif mode == "hang_child":
    import subprocess
    subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    time.sleep(30)
elif mode == "script":
    import json
    script = json.load(open(os.environ["FAKE_SCRIPT"], encoding="utf-8"))
    if '"verdict"' in data:  # prompt của trưởng nhóm
        verdict = {"verdict": "accept", "feedback": "Tốt", "next_instructions": "",
                   "chosen_index": 1, "title": script.get("title", "Truyện thử")}
        print(json.dumps(verdict, ensure_ascii=False))
    else:
        for marker, text in script["departments"].items():
            if marker in data:
                print(text)
                break
        else:
            print("không khớp phòng ban nào", file=sys.stderr)
            sys.exit(3)
elif mode == "hang":
    time.sleep(30)
