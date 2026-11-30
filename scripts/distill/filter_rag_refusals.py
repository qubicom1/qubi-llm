# -*- coding: utf-8 -*-
"""rag_sft_hard / rag_dpo_hard 에서 거절형 답변(rag_grounded에 잘못 섞인 것) 제거.
거절 = 거절 정규식 매칭 AND 길이<300 (짧은 형식적 거절만; 긴 부분답변은 보존).
백업 후 원본을 정리본으로 교체. DPO는 chosen이 거절인 행 제거."""
import json, re, shutil, os, glob

T = "data/training"
REFUSE = re.compile(r"명시되어 있지 않|제공되지 않|제공할 수 없|근거할 수 없|포함되어 있지 않|"
                    r"답할 수 없|답변할 수 없|알 수 없습니다|나와 있지 않|찾을 수 없|확인할 수 없|답변은 제공")

def asst(msgs):
    return " ".join(str(next((m.get("content","") for m in msgs if m.get("role")=="assistant"),"")).split())

def is_refusal(text):
    return bool(REFUSE.search(text)) and len(text) < 300

# ── 백업 ──
ts_dir = f"{T}/../../backups/rag_refusal_filter"
os.makedirs(ts_dir, exist_ok=True)
for f in ("rag_sft_hard.jsonl", "rag_dpo_hard.jsonl"):
    if not os.path.exists(f"{ts_dir}/{f}"):
        shutil.copy2(f"{T}/{f}", f"{ts_dir}/{f}")
print(f"백업: {os.path.abspath(ts_dir)}")

# ── SFT 필터 ──
sft = [json.loads(l) for l in open(f"{T}/rag_sft_hard.jsonl", encoding="utf-8") if l.strip()]
kept_sft, removed_hashes, borderline = [], set(), 0
for d in sft:
    a = asst(d.get("messages", []))
    if REFUSE.search(a) and len(a) >= 300:
        borderline += 1  # 거절어구 있으나 긴 부분답변 → 보존
    if is_refusal(a):
        h = d.get("question_hash")
        if h: removed_hashes.add(h)
        continue
    kept_sft.append(d)

print("")
print("=== rag_sft_hard ===")
print(f"  전체 {len(sft)} → 거절 제거 {len(sft)-len(kept_sft)} → 유지 {len(kept_sft)}")
print(f"  (경계: 거절어구+긴답변 {borderline}건은 부분답변으로 보존)")
# 구간별 (원본 3222 vs 이후)
orig_ref = sum(1 for d in sft[:3222] if is_refusal(asst(d.get("messages",[]))))
rec_ref  = sum(1 for d in sft[3222:] if is_refusal(asst(d.get("messages",[]))))
print(f"  구간별 거절: 원본[:3222] {orig_ref}건 / 이후[3222:] {rec_ref}건")

with open(f"{T}/rag_sft_hard.jsonl", "w", encoding="utf-8") as f:
    for d in kept_sft:
        f.write(json.dumps(d, ensure_ascii=False) + "\n")

# ── DPO 필터 (chosen이 거절 OR 제거된 question_hash) ──
dpo = [json.loads(l) for l in open(f"{T}/rag_dpo_hard.jsonl", encoding="utf-8") if l.strip()]
kept_dpo, drop_dpo = [], 0
for d in dpo:
    ch = d.get("chosen", [])
    ctext = " ".join(str(next((m.get("content","") for m in ch if m.get("role")=="assistant"),"")).split()) if isinstance(ch, list) else str(ch)
    h = d.get("question_hash")
    if (h and h in removed_hashes) or is_refusal(ctext):
        drop_dpo += 1
        continue
    kept_dpo.append(d)
print("")
print("=== rag_dpo_hard ===")
print(f"  전체 {len(dpo)} → 제거 {drop_dpo} → 유지 {len(kept_dpo)}")
with open(f"{T}/rag_dpo_hard.jsonl", "w", encoding="utf-8") as f:
    for d in kept_dpo:
        f.write(json.dumps(d, ensure_ascii=False) + "\n")

print("")
print("=== 결과 ===")
print(f"  rag_sft_hard: {sum(1 for _ in open(f'{T}/rag_sft_hard.jsonl',encoding='utf-8'))}행")
print(f"  rag_dpo_hard: {sum(1 for _ in open(f'{T}/rag_dpo_hard.jsonl',encoding='utf-8'))}행")
