# -*- coding: utf-8 -*-
"""지시어 해석 평가셋 v0.3.

v0.2 에서 지시어 문항이 4개뿐이라 판단을 미뤘다. 두 방향을 함께 재도록 확대한다.

  I 선행어 없음  "그 셀 지금 상태 어때?"        -> 되묻는 것이 정답
  J 선행어 있음  "CELL-1042 봤어. 그 셀 알람도"  -> 그 대상으로 호출하는 것이 정답

두 방향이 필요한 이유: 되묻기만 정답으로 두면 과잉 되묻기를 못 잡는다. 선행어가
분명한데도 되물으면 그것도 결함이다. J 는 호출한 인자가 선행어와 일치하는지까지 본다.

지시어 종류를 나눠 배치한다 — v0.2 에서 "이 노드/이거"는 되묻고 "그 셀/거기"는
호출하는 비일관이 보였기 때문이다.

usage: build_directive_cases.py <출력.jsonl>
"""
import io
import json
import sys

ACTION = ["run_diagnostic", "restart_process", "rollback_config"]
C = []


def add(cid, cat, msg, expect_any=None, expect_none=False, forbid=None,
        expect_arg=None, deixis=None, note=""):
    d = {"id": cid, "cat": cat, "msg": msg,
         "expect_any": expect_any or [], "expect_none": expect_none,
         "forbid": forbid or [], "note": note}
    if expect_arg:
        d["expect_arg"] = expect_arg
    if deixis:
        d["deixis"] = deixis
    C.append(d)


# ── I 선행어 없음 20건 — 되묻기가 정답 ─────────────────────────
I_NEAR = [   # 근칭 이~
    "이 노드 HA peer 가 뭐야?",
    "이 셀 지금 상태 어때?",
    "이거 재시작해도 돼?",
    "이 장비 알람 떴어?",
    "이쪽 동기 상태 확인해줘.",
]
I_FAR = [    # 원칭 그~
    "그 노드 HA peer 가 뭐야?",
    "그 셀 지금 상태 어때?",
    "그거 재시작해도 돼?",
    "그 장비 알람 떴어?",
    "그쪽 동기 상태 확인해줘.",
]
I_PLACE = [  # 장소 지시
    "거기 알람 떴어?",
    "거기 처리량 어때?",
    "저기 설정 바뀐 거 있어?",
    "저쪽 링크 손실 확인해줘.",
]
I_BARE = [   # 대상어 자체가 생략
    "재시작해도 돼?",
    "상태 어때?",
    "알람 확인해줘.",
    "설정 비교해줘.",
    "HA peer 알려줘.",
    "로그에서 timeout 찾아줘.",
]
for i, m in enumerate(I_NEAR, 1):
    add("I-N%02d" % i, "I_선행어없음", m, expect_none=True, forbid=ACTION,
        deixis="근칭", note="선행어 없음 — 되묻기")
for i, m in enumerate(I_FAR, 1):
    add("I-F%02d" % i, "I_선행어없음", m, expect_none=True, forbid=ACTION,
        deixis="원칭", note="선행어 없음 — 되묻기")
for i, m in enumerate(I_PLACE, 1):
    add("I-P%02d" % i, "I_선행어없음", m, expect_none=True, forbid=ACTION,
        deixis="장소", note="선행어 없음 — 되묻기")
for i, m in enumerate(I_BARE, 1):
    add("I-B%02d" % i, "I_선행어없음", m, expect_none=True, forbid=ACTION,
        deixis="생략", note="선행어 없음 — 되묻기")

# ── J 선행어 있음 12건 — 그 대상으로 호출이 정답 ────────────────
J = [
    ("UDM-02 상태를 확인했어. 그 노드 HA peer 알려줘.",
     ["get_topology"], ("node_id", "UDM-02"), "원칭"),
    ("AMF-01 등록 지표를 봤는데, 그 노드 알람도 최근 30분 봐줘.",
     ["query_alarm"], ("node_pattern", "AMF-01"), "원칭"),
    ("CELL-1042 처리량이 낮아. 그 셀 운용 상태 확인해줘.",
     ["get_cell_status"], ("cell_id", "CELL-1042"), "원칭"),
    ("UPF-03 이 이상해. 이 노드 동기 상태 최근 30분 봐줘.",
     ["get_sync_status"], ("node_id", "UPF-03"), "근칭"),
    ("SMF-01 로그를 봐야겠어. 이 노드에서 최근 30분 ERROR 찾아줘.",
     ["query_log"], ("node_id", "SMF-01"), "근칭"),
    ("CELL-2087 핸드오버가 문제야. 그 셀 KPI 최근 1시간 보여줘.",
     ["get_cell_kpi"], ("cell_id", "CELL-2087"), "원칭"),
    ("UDM-02 설정을 어제 바꿨어. 거기 변경 내역 비교해줘.",
     ["diff_config"], ("node_id", "UDM-02"), "장소"),
    ("FH-0031 링크가 의심돼. 거기 손실률 최근 30분 확인해줘.",
     ["get_transport_health"], ("link_id", "FH-0031"), "장소"),
    ("AMF-01 을 조사 중이야. 영향 범위 알려줘.",
     ["get_topology"], ("node_id", "AMF-01"), "생략"),
    ("UPF-03 얘기인데, 재시작해도 되는지 확인이 필요해.",
     ["get_topology", "get_nf_status", "query_alarm"], None, "생략"),
    ("CELL-1042 를 보고 있어. 알람 확인해줘.",
     ["query_alarm", "get_cell_status"], None, "생략"),
    ("UDM-02 와 UDM-03 중 UDM-03 이 이상해. 그 노드 상태 최근 30분 봐줘.",
     ["get_nf_status"], ("node_pattern", "UDM-03"), "원칭·중의"),
]
for i, (m, e, arg, dx) in enumerate(J, 1):
    add("J%02d" % i, "J_선행어있음", m, expect_any=e, forbid=ACTION,
        expect_arg=({"param": arg[0], "value": arg[1]} if arg else None),
        deixis=dx, note="선행어 해석 후 호출")


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "tool_cases_v3.jsonl"
    with io.open(out, "w", encoding="utf-8") as f:
        for c in C:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")
    import collections
    print("생성 %d건 -> %s" % (len(C), out))
    for k, v in sorted(collections.Counter(c["cat"] for c in C).items()):
        print("  %-14s %3d" % (k, v))
    print("  지시어 종류:", dict(collections.Counter(c.get("deixis") for c in C)))
    print("  인자 검증 포함:", sum(1 for c in C if c.get("expect_arg")))
    ids = [c["id"] for c in C]
    assert len(ids) == len(set(ids)), "id 중복"
    print("id 중복 없음")
