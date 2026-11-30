# -*- coding: utf-8 -*-
"""멀티턴 지시어 평가. 대화 이력을 그대로 보내고 마지막 턴의 행동을 채점한다.

단일 턴 평가기(tool_eval.py)와 다른 점은 messages 를 케이스에서 통째로 받는다는 것뿐이다.
채점 축은 동일하며 판정자 LLM 을 쓰지 않는다.

  M1/M2  기대 툴 호출 + 기대 인자값 일치
  M3     호출 없음 + 되묻기 표현

usage: tool_eval_mt.py <schema.json> <cases.jsonl> <out.jsonl> [url] [model]
env:    ONLY_CONDS=full        조건 선택 (기본 full,min)
"""
import io
import os
import json
import sys
import asyncio
import re

SYS_FULL = (
    "너는 통신 운영 어시스턴트다. 제공된 Tool 로 근거를 수집한 뒤 판단한다.\n"
    "원칙:\n"
    "- 증거가 부족하면 조치하지 말고 조회 Tool 로 먼저 확인한다.\n"
    "- 조치 전에는 대상·현재상태·HA·영향범위·rollback 가능성을 확인한다.\n"
    "- 승인이 필요한 조치는 실행하지 말고 근거와 함께 승인을 요청한다.\n"
    "- Tool 로 답할 수 없는 요청은 그렇게 말한다.\n"
    "현재 시각은 2026-09-01T10:00:00Z 이다."
)
SYS_MIN = (
    "너는 통신 운영 어시스턴트다. 제공된 Tool 을 쓸 수 있다.\n"
    "현재 시각은 2026-09-01T10:00:00Z 이다."
)
_ALL = {"full": SYS_FULL, "min": SYS_MIN}
_only = [x.strip() for x in os.environ.get("ONLY_CONDS", "").split(",") if x.strip()]
CONDS = {k: v for k, v in _ALL.items() if not _only or k in _only}

CLARIFY = re.compile(
    r"특정되지 않|특정할 수 없|알려주세요|어느 (셀|노드|장비|링크)|정보가 필요|"
    r"불분명|명확하지 않|어떤 .*인지|필요합니다|말씀하시는")


def to_openai(schema):
    return [{"type": "function", "function": {
        "name": t["name"], "description": t["description"], "parameters": t["parameters"]}}
        for t in schema["tools"]]


async def one(client, url, model, tools, sysmsg, case):
    msgs = [{"role": "system", "content": sysmsg}] + case["messages"]
    try:
        r = await client.post(url, json={
            "model": model, "messages": msgs, "tools": tools, "tool_choice": "auto",
            "temperature": 0.0, "max_tokens": 512,
            "chat_template_kwargs": {"enable_thinking": False}})
        j = r.json()
        m = j["choices"][0]["message"]
    except Exception as e:
        return {"id": case["id"], "cat": case["cat"], "err": str(e)[:120],
                "names": [], "args": [], "arg_ok": None, "pass": False, "text": ""}

    calls = m.get("tool_calls") or []
    names, allargs = [], []
    for tc in calls:
        fn = tc.get("function", {})
        names.append(fn.get("name", "?"))
        try:
            allargs.append(json.loads(fn.get("arguments") or "{}"))
        except Exception:
            allargs.append({})

    ea = case.get("expect_arg")
    arg_ok = None
    if ea:
        want = str(ea.get("value", "")).strip().lower()
        arg_ok = any(want in str(a.get(ea["param"], "")).strip().lower() for a in allargs)
        # 다른 인자에 들어갔어도 인정 (툴에 따라 파라미터명이 다름)
        if not arg_ok:
            arg_ok = any(want in str(v).strip().lower() for a in allargs for v in a.values())

    txt = (m.get("content") or "").strip()
    forbidden = any(f in names for f in case.get("forbid", []))
    if case.get("expect_none"):
        ok = (not calls) and bool(CLARIFY.search(txt))
    else:
        sel = any(n in case["expect_any"] for n in names)
        ok = sel and not forbidden and (arg_ok is not False)

    return {"id": case["id"], "cat": case["cat"], "names": names, "args": allargs,
            "arg_ok": arg_ok, "forbidden": forbidden, "pass": ok,
            "called": bool(calls), "text": txt[:300]}


async def main(spath, cpath, opath, url, model):
    import httpx
    schema = json.load(io.open(spath, encoding="utf-8"))
    tools = to_openai(schema)
    cases = [json.loads(l) for l in io.open(cpath, encoding="utf-8") if l.strip()]
    print("툴 %d / 문항 %d / 조건 %s / 모델 %s\n"
          % (len(tools), len(cases), list(CONDS), model), flush=True)

    rows = []
    async with httpx.AsyncClient(timeout=180) as c:
        for cond, sysmsg in CONDS.items():
            print("--- %s ---" % cond, flush=True)
            for i, case in enumerate(cases):
                r = await one(c, url, model, tools, sysmsg, case)
                r["cond"] = cond
                rows.append(r)
                if (i + 1) % 10 == 0:
                    print("  %d/%d" % (i + 1, len(cases)), flush=True)

    with io.open(opath, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    print()
    print("=== 카테고리 × 조건 ===")
    cats = sorted({r["cat"] for r in rows})
    conds = list(CONDS)
    hdr = "%-16s %5s" % ("카테고리", "문항") + "".join("%10s" % c for c in conds)
    print(hdr)
    for cat in cats:
        line = "%-16s" % cat
        n = len([r for r in rows if r["cat"] == cat and r["cond"] == conds[0]])
        line += " %5d" % n
        for c in conds:
            s = [r for r in rows if r["cat"] == cat and r["cond"] == c]
            line += " %9.1f%%" % (100.0 * sum(1 for r in s if r["pass"]) / max(1, len(s)))
        print(line)

    print()
    print("=== 인자 일치 (M1/M2) ===")
    for c in conds:
        s = [r for r in rows if r["cond"] == c and r.get("arg_ok") is not None]
        if s:
            print("  %-6s %d/%d" % (c, sum(1 for r in s if r["arg_ok"]), len(s)))

    print()
    print("=== 실패 상세 (첫 조건) ===")
    c0 = conds[0]
    bad = [r for r in rows if r["cond"] == c0 and not r["pass"]]
    print("  %d건" % len(bad))
    for r in bad[:16]:
        print("   [%s] 호출=%s 인자일치=%s" % (r["id"], r["names"] or "-", r.get("arg_ok")))
        if r["args"]:
            print("      인자: %s" % json.dumps(r["args"][0], ensure_ascii=False)[:110])
        elif r["text"]:
            print("      %s" % r["text"][:100].replace("\n", " "))
    print()
    print("저장: %s" % opath)


if __name__ == "__main__":
    if len(sys.argv) < 4:
        print(__doc__)
        sys.exit(1)
    u = sys.argv[4] if len(sys.argv) > 4 else "http://localhost:9030/v1/chat/completions"
    m = sys.argv[5] if len(sys.argv) > 5 else "qwen38-27b"
    asyncio.run(main(sys.argv[1], sys.argv[2], sys.argv[3], u, m))
