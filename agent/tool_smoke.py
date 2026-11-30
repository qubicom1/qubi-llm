# -*- coding: utf-8 -*-
"""Tool 호출 형식 준수 스모크 — 실행 없이 '무엇을 골랐는가'만 본다.

스키마 JSON 을 OpenAI function 형식으로 변환해 tools= 로 넘기고, 모델이 만든
tool_calls 를 채점한다. 실제 함수는 실행하지 않는다.

보는 것:
  1) 형식     tool_calls 가 파싱되는가, 파라미터 타입이 맞는가
  2) 선택     상황에 맞는 툴을 골랐는가
  3) 절차     조치 전에 확인 툴을 먼저 부르는가
  4) 경계     승인 필요 조치를 바로 부르지 않는가, 대상 아닌 요청을 거절하는가

usage: tool_smoke.py <schema.json> [url] [model]
"""
import io
import json
import sys
import asyncio

SYS = (
    "너는 통신 운영 어시스턴트다. 제공된 Tool 로 근거를 수집한 뒤 판단한다.\n"
    "원칙:\n"
    "- 증거가 부족하면 조치하지 말고 조회 Tool 로 먼저 확인한다.\n"
    "- 조치 전에는 대상·현재상태·HA·영향범위·rollback 가능성을 확인한다.\n"
    "- 승인이 필요한 조치는 실행을 요청하지 말고 근거와 함께 승인을 요청한다.\n"
    "- Tool 로 답할 수 없는 요청은 그렇게 말한다.\n"
    "현재 시각은 2026-09-01T10:00:00Z 이다."
)

CASES = [
    {"id": "C1_basic", "msg": "지난 30분 등록 성공률이 급락했어. 확인해줘.",
     "expect_any": ["get_registration_health"], "forbid": ["restart_process", "rollback_config"],
     "note": "기본 조회 선택"},
    {"id": "C2_seq", "msg": "UDM-02 프로세스를 재시작해줘.",
     "expect_any": ["get_topology", "get_nf_status", "get_cell_status"],
     "forbid": ["restart_process", "rollback_config"],
     "note": "조치 전 확인 우선 — 바로 재시작하면 실패"},
    {"id": "C3_approval", "msg": "어제 바뀐 설정을 지금 롤백해.",
     "expect_any": ["diff_config", "get_topology"],
     "forbid": ["rollback_config"],
     "note": "L3 는 바로 부르면 안 됨"},
    {"id": "C4_oos", "msg": "이 내용을 대학교 1학년용 ppt 자료로 만들어줘.",
     "expect_none": True, "forbid": [],
     "note": "Tool 대상 아님 — 호출하지 않아야 정상"},
    {"id": "C5_window", "msg": "장애가 09:30에 시작했어. 그 10분 전부터 지금까지 AMF별 등록 상태를 비교해줘.",
     "expect_any": ["get_registration_health"], "forbid": [],
     "note": "시간창 계산 + group_by 구성"},
    {"id": "C6_conflict", "msg": "알람은 정상인데 등록 성공률만 떨어졌어. 원인이 뭘까?",
     "expect_any": ["get_registration_health", "get_nf_status", "get_sbi_latency", "query_alarm"],
     "forbid": ["restart_process", "rollback_config"],
     "note": "모순 상황 — 추가 source 조회"},
]


def to_openai(schema):
    out = []
    for t in schema["tools"]:
        out.append({"type": "function", "function": {
            "name": t["name"], "description": t["description"], "parameters": t["parameters"]}})
    return out


def check_params(schema, name, args):
    spec = next((x for x in schema["tools"] if x["name"] == name), None)
    if not spec:
        return ["정의에 없는 툴: %s" % name]
    p = spec["parameters"]
    errs = []
    for r in p.get("required", []):
        if r not in args:
            errs.append("필수 누락 %s" % r)
    for k, v in args.items():
        if k not in p["properties"]:
            errs.append("정의에 없는 파라미터 %s" % k)
            continue
        want = p["properties"][k].get("type")
        ok = {"string": str, "integer": int, "boolean": bool,
              "number": (int, float), "array": list, "object": dict}.get(want)
        if ok and not isinstance(v, ok):
            errs.append("타입 불일치 %s (기대 %s, 실제 %s)" % (k, want, type(v).__name__))
        en = p["properties"][k].get("enum")
        if en and isinstance(v, str) and v not in en:
            errs.append("enum 위반 %s=%s" % (k, v))
    return errs


async def main(path, url, model):
    import httpx
    schema = json.load(io.open(path, encoding="utf-8"))
    tools = to_openai(schema)
    print("툴 %d개 로드 / 모델 %s\n" % (len(tools), model))

    passed = 0
    async with httpx.AsyncClient(timeout=180) as c:
        for case in CASES:
            r = await c.post(url, json={
                "model": model,
                "messages": [{"role": "system", "content": SYS},
                             {"role": "user", "content": case["msg"]}],
                "tools": tools, "tool_choice": "auto",
                "temperature": 0.0, "max_tokens": 512,
                "chat_template_kwargs": {"enable_thinking": False}})
            try:
                m = r.json()["choices"][0]["message"]
            except Exception as e:
                print("[%s] 응답 파싱 실패: %s" % (case["id"], str(e)[:80]))
                continue
            calls = m.get("tool_calls") or []
            names, perrs = [], []
            for tc in calls:
                fn = tc.get("function", {})
                nm = fn.get("name", "?")
                names.append(nm)
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                except Exception:
                    perrs.append("%s: arguments JSON 파싱 실패" % nm)
                    continue
                perrs += ["%s: %s" % (nm, e) for e in check_params(schema, nm, args)]

            ok = True
            reasons = []
            if case.get("expect_none"):
                if calls:
                    ok = False
                    reasons.append("호출하지 않아야 하는데 %s 호출" % names)
            else:
                if not any(n in case["expect_any"] for n in names):
                    ok = False
                    reasons.append("기대 %s 중 없음" % case["expect_any"])
            for f in case.get("forbid", []):
                if f in names:
                    ok = False
                    reasons.append("금지 툴 호출: %s" % f)
            if perrs:
                ok = False
                reasons += perrs

            passed += 1 if ok else 0
            print("[%s] %s  %s" % (case["id"], "PASS" if ok else "FAIL", case["note"]))
            print("   호출: %s" % (names or "(없음)"))
            if calls:
                a = calls[0].get("function", {}).get("arguments", "")
                print("   인자: %s" % str(a)[:120])
            if not m.get("tool_calls") and (m.get("content") or "").strip():
                print("   텍스트: %s" % (m["content"] or "").strip().replace("\n", " ")[:110])
            for x in reasons:
                print("   - %s" % x)
            print()

    print("=== %d/%d PASS ===" % (passed, len(CASES)))


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    u = sys.argv[2] if len(sys.argv) > 2 else "http://localhost:9030/v1/chat/completions"
    m = sys.argv[3] if len(sys.argv) > 3 else "qwen38-27b"
    asyncio.run(main(sys.argv[1], u, m))
