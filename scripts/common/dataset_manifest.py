# -*- coding: utf-8 -*-
"""학습 산출물에 '무엇으로 학습했는지' 를 지워지지 않게 남긴다.

만든 이유 — 실제로 겪은 두 사고:
 1) 티처 v3 가 v2 를 버리고 베이스에서 다시 시작했는데, 어댑터와 중간 병합본이
    공간 확보로 삭제되면서 39,022건 학습이 살아있는지조차 확인할 수 없게 됐다.
 2) 배포 8B(allcleanfilt)와 그 직전 모델(allclean_8b_r32e2)이 스크립트상
    같은 경로 allclean_sft_train.jsonl 을 쓰는데, 그 파일은 이후 덮어써졌다.
    현재 디스크의 7,061건은 배포 모델이 학습한 그 내용이 아니다.

경로 이름만으로는 재현이 안 된다. 내용 해시를 남겨야 한다.

사용:
  python scripts/common/dataset_manifest.py write <출력디렉터리> <데이터파일...>   # 기록
  python scripts/common/dataset_manifest.py show  <출력디렉터리>                    # 조회
  python scripts/common/dataset_manifest.py check <출력디렉터리>                    # 현재 파일과 대조
  python scripts/common/dataset_manifest.py snapshot <출력json> <데이터파일...>     # 전수 스냅샷
"""
import hashlib, json, os, sys, datetime, subprocess

NAME = "dataset_manifest.json"

def digest(path, cap_mb=None):
    h = hashlib.sha256(); n = 0
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk); n += len(chunk)
    return h.hexdigest(), n

def lines(path):
    try:
        with open(path, "rb") as f:
            return sum(1 for _ in f)
    except Exception:
        return -1

def describe(path):
    if not os.path.exists(path):
        return {"path": path, "exists": False}
    sha, size = digest(path)
    st = os.stat(path)
    return {"path": os.path.relpath(path, "."),
            "exists": True, "sha256": sha, "bytes": size, "lines": lines(path),
            "mtime": datetime.datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds")}

def git_rev():
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"],
                                       cwd=".",
                                       stderr=subprocess.DEVNULL).decode().strip()
    except Exception:
        return None

def cmd_write(out_dir, files):
    os.makedirs(out_dir, exist_ok=True)
    env_keys = ["STUDENT_BASE_MODEL", "STUDENT_LORA_RANK", "STUDENT_LORA_ALPHA",
                "STUDENT_EPOCHS", "STUDENT_EVAL_STEPS", "DPO_BASE", "DPO_LORA_RANK",
                "DPO_EPOCHS", "DPO_LR", "DPO_BETA", "CUDA_VISIBLE_DEVICES"]
    man = {"written_at": datetime.datetime.now().isoformat(timespec="seconds"),
           "output_dir": out_dir, "git": git_rev(),
           "env": {k: os.environ[k] for k in env_keys if k in os.environ},
           "datasets": [describe(p) for p in files]}
    p = os.path.join(out_dir, NAME)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(man, f, ensure_ascii=False, indent=2)
    print("  [manifest] %s" % p)
    for d in man["datasets"]:
        if d.get("exists"):
            print("     %-46s %8s줄  %s" % (d["path"].split("/")[-1], format(d["lines"], ","), d["sha256"][:16]))
    return 0

def cmd_show(out_dir):
    p = os.path.join(out_dir, NAME)
    if not os.path.exists(p):
        print("  매니페스트 없음: %s" % p); return 1
    print(open(p, encoding="utf-8").read()); return 0

def cmd_check(out_dir):
    p = os.path.join(out_dir, NAME)
    if not os.path.exists(p):
        print("  매니페스트 없음 — 이 산출물은 추적 불가"); return 1
    man = json.load(open(p, encoding="utf-8"))
    R = ""
    bad = 0
    print("  기록 시각 %s / git %s" % (man["written_at"], man.get("git")))
    for d in man["datasets"]:
        full = R + d["path"]
        if not os.path.exists(full):
            print("  [삭제됨]   %s" % d["path"]); bad += 1; continue
        sha, _ = digest(full)
        if sha == d["sha256"]:
            print("  [일치]     %-44s %s줄" % (d["path"].split("/")[-1], format(d["lines"], ",")))
        else:
            print("  [변경됨]   %s" % d["path"])
            print("             학습 시 %s (%s줄)" % (d["sha256"][:16], format(d["lines"], ",")))
            print("             현재    %s (%s줄)" % (sha[:16], format(lines(full), ",")))
            bad += 1
    print("  → %s" % ("모두 일치 — 재현 가능" if bad == 0 else "%d개 불일치 — 그대로는 재현 불가" % bad))
    return 0 if bad == 0 else 2

def cmd_snapshot(out_json, files):
    snap = {"taken_at": datetime.datetime.now().isoformat(timespec="seconds"),
            "git": git_rev(), "files": [describe(p) for p in files]}
    os.makedirs(os.path.dirname(out_json) or ".", exist_ok=True)
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(snap, f, ensure_ascii=False, indent=2)
    ok = sum(1 for d in snap["files"] if d.get("exists"))
    print("  스냅샷 %s — %d개 파일 기록" % (out_json, ok))
    return 0

if __name__ == "__main__":
    if len(sys.argv) < 3:
        print(__doc__); sys.exit(1)
    c = sys.argv[1]
    if c == "write":    sys.exit(cmd_write(sys.argv[2], sys.argv[3:]))
    if c == "show":     sys.exit(cmd_show(sys.argv[2]))
    if c == "check":    sys.exit(cmd_check(sys.argv[2]))
    if c == "snapshot": sys.exit(cmd_snapshot(sys.argv[2], sys.argv[3:]))
    print(__doc__); sys.exit(1)
