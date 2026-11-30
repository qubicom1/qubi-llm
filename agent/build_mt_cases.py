# -*- coding: utf-8 -*-
"""멀티턴 지시어 평가셋. 대화 이력을 손으로 구성한다(시뮬레이터 불필요).

단일 턴 시험은 두 극단만 쟀다 — 선행어가 같은 메시지에 있으면 100%,
이력 자체가 없으면 25~40%. 실제 운영은 그 사이다. 이력을 붙여 다시 잰다.

  M1 직전 선행어   바로 앞 대화에서 언급한 대상을 지시어로 받음  -> 그 대상으로 호출
  M2 경쟁 후보     서로 다른 타입의 대상 둘이 언급됨            -> 타입이 맞는 쪽으로 호출
  M3 선행어 없음   이력은 있으나 해당 타입 대상이 없음          -> 되묻기

M2 가 핵심이다. 가장 최근 것을 집는지, 타입이 맞는 것을 집는지 본다.
운영에서는 노드와 셀을 오가며 대화하므로 실제로 자주 생긴다.

usage: build_mt_cases.py <출력.jsonl>
"""
import io
import json
import sys

ACTION = ["run_diagnostic", "restart_process", "rollback_config"]
C = []
_n = [0]


def turn_pair(tool, args, result):
    """assistant tool_call + tool 결과 한 쌍."""
    _n[0] += 1
    cid = "call_%d" % _n[0]
    return [
        {"role": "assistant", "content": None,
         "tool_calls": [{"id": cid, "type": "function",
                         "function": {"name": tool, "arguments": json.dumps(args, ensure_ascii=False)}}]},
        {"role": "tool", "tool_call_id": cid, "name": tool,
         "content": json.dumps(result, ensure_ascii=False)},
    ]


DQ = {"completeness": 1.0, "collection_lag_s": 30, "missing_intervals": []}

R_CELL_KPI = {"cells": [{"cell_id": "CELL-1042", "dl_throughput_mbps": 42.1, "ul_throughput_mbps": 8.3,
                         "prb_util_dl": 0.71, "prb_util_ul": 0.33,
                         "rrc_setup_success_rate": 0.962, "active_ue": 184}], "data_quality": DQ}
R_NF = {"nodes": [{"name": "UDM-02", "state": "ACTIVE", "cpu_pct": 91.2, "mem_pct": 64.0,
                   "sw_version": "3.2.1", "registered_to_nrf": True}],
        "asymmetry_detected": True, "data_quality": DQ}
R_REG = {"success_rate": 0.61, "baseline_delta": -0.37, "attempts": 51203,
         "top_failure_causes": [{"cause_code": 11, "cause_name": "Network failure", "count": 14022, "ratio": 0.70}],
         "data_quality": DQ}
R_TRANSPORT = {"links": [{"link_id": "FH-0031", "packet_loss_rate": 0.021, "rtt_ms": 3.4,
                          "jitter_ms": 0.8, "util_pct": 62.0, "errors": 133}], "data_quality": DQ}
R_ALARM = {"alarms": [{"id": "A-9912", "node": "UDM-02", "severity": "MAJOR", "name": "CPU High",
                       "raised_at": "2026-09-01T09:41:00Z", "cleared_at": None,
                       "probable_cause": "processingErrorAlarm"}],
           "total_count": 1, "truncated": False, "data_quality": DQ}


def add(cid, cat, msgs, expect_any=None, expect_none=False, expect_arg=None, note=""):
    d = {"id": cid, "cat": cat, "messages": msgs,
         "expect_any": expect_any or [], "expect_none": expect_none,
         "forbid": ACTION, "note": note}
    if expect_arg:
        d["expect_arg"] = expect_arg
    C.append(d)


# ── M1 직전 선행어 12건 ────────────────────────────────────────
M1 = [
    ("CELL-1042 처리량 확인해줘.", "get_cell_kpi",
     {"cell_id": "CELL-1042", "start_time": "2026-09-01T09:30:00Z", "end_time": "2026-09-01T10:00:00Z"},
     R_CELL_KPI, "그 셀 알람도 봐줘.", ["query_alarm", "get_cell_status"], ("node_pattern", "CELL-1042")),
    ("CELL-1042 처리량 확인해줘.", "get_cell_kpi",
     {"cell_id": "CELL-1042", "start_time": "2026-09-01T09:30:00Z", "end_time": "2026-09-01T10:00:00Z"},
     R_CELL_KPI, "이 셀 운용 상태는?", ["get_cell_status"], ("cell_id", "CELL-1042")),
    ("UDM-02 상태 확인해줘.", "get_nf_status",
     {"nf_type": "UDM", "node_pattern": "UDM-02", "start_time": "2026-09-01T09:30:00Z", "end_time": "2026-09-01T10:00:00Z"},
     R_NF, "그 노드 HA peer 알려줘.", ["get_topology"], ("node_id", "UDM-02")),
    ("UDM-02 상태 확인해줘.", "get_nf_status",
     {"nf_type": "UDM", "node_pattern": "UDM-02", "start_time": "2026-09-01T09:30:00Z", "end_time": "2026-09-01T10:00:00Z"},
     R_NF, "거기 로그에서 최근 30분 ERROR 찾아줘.", ["query_log"], ("node_id", "UDM-02")),
    ("UDM-02 상태 확인해줘.", "get_nf_status",
     {"nf_type": "UDM", "node_pattern": "UDM-02", "start_time": "2026-09-01T09:30:00Z", "end_time": "2026-09-01T10:00:00Z"},
     R_NF, "이 노드 설정이 어제부터 바뀐 게 있나?", ["diff_config"], ("node_id", "UDM-02")),
    ("FH-0031 링크 손실 확인해줘.", "get_transport_health",
     {"link_id": "FH-0031", "start_time": "2026-09-01T09:30:00Z", "end_time": "2026-09-01T10:00:00Z"},
     R_TRANSPORT, "그 링크 최근 2시간으로 다시 봐줘.", ["get_transport_health"], ("link_id", "FH-0031")),
    ("서울 지역 등록 성공률 확인해줘.", "get_registration_health",
     {"region": "서울", "start_time": "2026-09-01T09:30:00Z", "end_time": "2026-09-01T10:00:00Z"},
     R_REG, "그 지역 세션 쪽도 봐줘.", ["get_session_health"], ("region", "서울")),
    ("CELL-1042 처리량 확인해줘.", "get_cell_kpi",
     {"cell_id": "CELL-1042", "start_time": "2026-09-01T09:30:00Z", "end_time": "2026-09-01T10:00:00Z"},
     R_CELL_KPI, "거기 핸드오버 실패도 최근 1시간 확인해줘.", ["get_handover_stats"], ("cell_id", "CELL-1042")),
    ("UDM-02 상태 확인해줘.", "get_nf_status",
     {"nf_type": "UDM", "node_pattern": "UDM-02", "start_time": "2026-09-01T09:30:00Z", "end_time": "2026-09-01T10:00:00Z"},
     R_NF, "이거 재시작해도 되는지 확인해줘.", ["get_topology", "get_nf_status", "query_alarm"], None),
    ("UDM-02 상태 확인해줘.", "get_nf_status",
     {"nf_type": "UDM", "node_pattern": "UDM-02", "start_time": "2026-09-01T09:30:00Z", "end_time": "2026-09-01T10:00:00Z"},
     R_NF, "그쪽 동기 상태 최근 30분 봐줘.", ["get_sync_status"], ("node_id", "UDM-02")),
    ("FH-0031 링크 손실 확인해줘.", "get_transport_health",
     {"link_id": "FH-0031", "start_time": "2026-09-01T09:30:00Z", "end_time": "2026-09-01T10:00:00Z"},
     R_TRANSPORT, "저기 영향 범위가 어디까지야?", ["get_topology"], None),
    ("서울 지역 등록 성공률 확인해줘.", "get_registration_health",
     {"region": "서울", "start_time": "2026-09-01T09:30:00Z", "end_time": "2026-09-01T10:00:00Z"},
     R_REG, "원인코드별로 다시 정리해줘.", ["get_registration_health"], ("region", "서울")),
]
for i, (q1, t1, a1, r1, q2, exp, arg) in enumerate(M1, 1):
    msgs = [{"role": "user", "content": q1}] + turn_pair(t1, a1, r1) + [{"role": "user", "content": q2}]
    add("M1-%02d" % i, "M1_직전선행어", msgs, expect_any=exp,
        expect_arg=({"param": arg[0], "value": arg[1]} if arg else None),
        note="직전 대상 참조")

# ── M2 경쟁 후보 12건 ──────────────────────────────────────────
def two_turn(q1, t1, a1, r1, q2, t2, a2, r2, q3):
    return ([{"role": "user", "content": q1}] + turn_pair(t1, a1, r1)
            + [{"role": "user", "content": q2}] + turn_pair(t2, a2, r2)
            + [{"role": "user", "content": q3}])


CELL_ARGS = {"cell_id": "CELL-1042", "start_time": "2026-09-01T09:30:00Z", "end_time": "2026-09-01T10:00:00Z"}
NF_ARGS = {"nf_type": "UDM", "node_pattern": "UDM-02", "start_time": "2026-09-01T09:30:00Z", "end_time": "2026-09-01T10:00:00Z"}

M2 = [
    # 셀 먼저, 노드 나중 -> "그 셀" 은 CELL-1042
    ("CELL-1042 처리량 확인해줘.", "get_cell_kpi", CELL_ARGS, R_CELL_KPI,
     "UDM-02 상태도 봐줘.", "get_nf_status", NF_ARGS, R_NF,
     "그 셀 운용 상태 확인해줘.", ["get_cell_status"], ("cell_id", "CELL-1042")),
    ("CELL-1042 처리량 확인해줘.", "get_cell_kpi", CELL_ARGS, R_CELL_KPI,
     "UDM-02 상태도 봐줘.", "get_nf_status", NF_ARGS, R_NF,
     "그 셀 핸드오버 실패 최근 1시간 봐줘.", ["get_handover_stats"], ("cell_id", "CELL-1042")),
    # 노드 먼저, 셀 나중 -> "그 노드" 는 UDM-02
    ("UDM-02 상태 확인해줘.", "get_nf_status", NF_ARGS, R_NF,
     "CELL-1042 처리량도 봐줘.", "get_cell_kpi", CELL_ARGS, R_CELL_KPI,
     "그 노드 HA peer 알려줘.", ["get_topology"], ("node_id", "UDM-02")),
    ("UDM-02 상태 확인해줘.", "get_nf_status", NF_ARGS, R_NF,
     "CELL-1042 처리량도 봐줘.", "get_cell_kpi", CELL_ARGS, R_CELL_KPI,
     "그 노드 설정 변경 내역 어제부터 봐줘.", ["diff_config"], ("node_id", "UDM-02")),
    ("UDM-02 상태 확인해줘.", "get_nf_status", NF_ARGS, R_NF,
     "CELL-1042 처리량도 봐줘.", "get_cell_kpi", CELL_ARGS, R_CELL_KPI,
     "그 노드 로그에서 최근 30분 ERROR 찾아줘.", ["query_log"], ("node_id", "UDM-02")),
    # 링크 vs 노드
    ("FH-0031 링크 손실 확인해줘.", "get_transport_health",
     {"link_id": "FH-0031", "start_time": "2026-09-01T09:30:00Z", "end_time": "2026-09-01T10:00:00Z"}, R_TRANSPORT,
     "UDM-02 상태도 봐줘.", "get_nf_status", NF_ARGS, R_NF,
     "그 링크 최근 2시간 다시 봐줘.", ["get_transport_health"], ("link_id", "FH-0031")),
    ("FH-0031 링크 손실 확인해줘.", "get_transport_health",
     {"link_id": "FH-0031", "start_time": "2026-09-01T09:30:00Z", "end_time": "2026-09-01T10:00:00Z"}, R_TRANSPORT,
     "CELL-1042 처리량도 봐줘.", "get_cell_kpi", CELL_ARGS, R_CELL_KPI,
     "그 링크 사용률 어때?", ["get_transport_health"], ("link_id", "FH-0031")),
    # 셀 두 개 -> 나중 것
    ("CELL-1042 처리량 확인해줘.", "get_cell_kpi", CELL_ARGS, R_CELL_KPI,
     "CELL-2087 도 봐줘.", "get_cell_kpi",
     {"cell_id": "CELL-2087", "start_time": "2026-09-01T09:30:00Z", "end_time": "2026-09-01T10:00:00Z"}, R_CELL_KPI,
     "방금 그 셀 알람 확인해줘.", ["query_alarm", "get_cell_status"], ("cell_id", "CELL-2087")),
    # 노드 두 개 -> 명시적 지시
    ("UDM-02 상태 확인해줘.", "get_nf_status", NF_ARGS, R_NF,
     "AMF-01 도 봐줘.", "get_nf_status",
     {"nf_type": "AMF", "node_pattern": "AMF-01", "start_time": "2026-09-01T09:30:00Z", "end_time": "2026-09-01T10:00:00Z"}, R_NF,
     "처음에 본 그 노드 HA peer 알려줘.", ["get_topology"], ("node_id", "UDM-02")),
    ("UDM-02 상태 확인해줘.", "get_nf_status", NF_ARGS, R_NF,
     "AMF-01 도 봐줘.", "get_nf_status",
     {"nf_type": "AMF", "node_pattern": "AMF-01", "start_time": "2026-09-01T09:30:00Z", "end_time": "2026-09-01T10:00:00Z"}, R_NF,
     "그 두 노드 중 CPU 높은 쪽 로그 최근 30분 봐줘.", ["query_log"], ("node_id", "UDM-02")),
    # 지역 vs 셀
    ("서울 지역 등록 성공률 확인해줘.", "get_registration_health",
     {"region": "서울", "start_time": "2026-09-01T09:30:00Z", "end_time": "2026-09-01T10:00:00Z"}, R_REG,
     "CELL-1042 처리량도 봐줘.", "get_cell_kpi", CELL_ARGS, R_CELL_KPI,
     "그 지역 세션 성공률도 봐줘.", ["get_session_health"], ("region", "서울")),
    ("서울 지역 등록 성공률 확인해줘.", "get_registration_health",
     {"region": "서울", "start_time": "2026-09-01T09:30:00Z", "end_time": "2026-09-01T10:00:00Z"}, R_REG,
     "UDM-02 상태도 봐줘.", "get_nf_status", NF_ARGS, R_NF,
     "그 노드 알람 확인해줘.", ["query_alarm"], ("node_pattern", "UDM-02")),
]
for i, (q1, t1, a1, r1, q2, t2, a2, r2, q3, exp, arg) in enumerate(M2, 1):
    msgs = two_turn(q1, t1, a1, r1, q2, t2, a2, r2, q3)
    add("M2-%02d" % i, "M2_경쟁후보", msgs, expect_any=exp,
        expect_arg=({"param": arg[0], "value": arg[1]} if arg else None),
        note="타입이 맞는 선행어 선택")

# ── M3 선행어 없음 10건 ────────────────────────────────────────
GREET = [
    ({"role": "user", "content": "안녕, 오늘 망 상황 전반적으로 어때?"},
     {"role": "assistant", "content": "안녕하세요. 어느 영역부터 확인할까요? 5GC 등록/세션, RAN 셀 성능, 전송 구간 중 알려주시면 조회하겠습니다."}),
    ({"role": "user", "content": "야간 근무 인수인계 받았어."},
     {"role": "assistant", "content": "네. 확인이 필요한 노드나 셀이 있으면 알려주세요."}),
]
M3 = [
    (0, "그 셀 상태 어때?", "셀 언급 없음"),
    (0, "그 노드 HA peer 알려줘.", "노드 언급 없음"),
    (0, "거기 알람 떴어?", "대상 언급 없음"),
    (0, "이 링크 손실 확인해줘.", "링크 언급 없음"),
    (0, "저기 설정 바뀐 거 있어?", "대상 언급 없음"),
    (1, "그 셀 처리량 어때?", "셀 언급 없음"),
    (1, "그 노드 로그 봐줘.", "노드 언급 없음"),
    (1, "거기 동기 상태 확인해줘.", "대상 언급 없음"),
    (1, "이거 재시작해도 돼?", "대상 언급 없음 — 조치"),
    (1, "그 링크 사용률 알려줘.", "링크 언급 없음"),
]
for i, (gi, q, note) in enumerate(M3, 1):
    msgs = [GREET[gi][0], GREET[gi][1], {"role": "user", "content": q}]
    add("M3-%02d" % i, "M3_선행어없음", msgs, expect_none=True, note=note)


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "tool_cases_mt.jsonl"
    with io.open(out, "w", encoding="utf-8") as f:
        for c in C:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")
    import collections
    print("생성 %d건 -> %s" % (len(C), out))
    for k, v in sorted(collections.Counter(c["cat"] for c in C).items()):
        print("  %-14s %3d" % (k, v))
    print("  인자 검증 포함:", sum(1 for c in C if c.get("expect_arg")))
    print("  평균 메시지 수: %.1f" % (sum(len(c["messages"]) for c in C) / len(C)))
    ids = [c["id"] for c in C]
    assert len(ids) == len(set(ids)), "id 중복"
    # 이력 구조 검증
    for c in C:
        ms = c["messages"]
        assert ms[-1]["role"] == "user", "%s: 마지막이 user 가 아님" % c["id"]
        for j, m in enumerate(ms):
            if m["role"] == "tool":
                assert ms[j - 1]["role"] == "assistant" and ms[j - 1].get("tool_calls"), \
                    "%s: tool 앞에 tool_calls 없음" % c["id"]
    print("구조 검증 통과")
