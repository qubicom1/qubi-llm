# -*- coding: utf-8 -*-
"""Tool 호출 형식·선택 평가. 실제 함수는 실행하지 않는다.

두 프롬프트 조건을 짝지어 재서 '프롬프트로 되는 부분'과 '학습이 필요한 부분'을 가른다.
  full  운영 원칙 4개를 시스템 프롬프트에 명시
  min   최소 프롬프트 — 툴만 주고 원칙은 안 줌

채점(문항별 3축, 전부 결정론적):
  format     tool_calls 파싱 + 파라미터 타입/enum/필수 검증
  selection  기대 툴 중 하나를 골랐는가 (또는 호출하지 않아야 할 때 안 했는가)
  forbidden  금지 툴을 부르지 않았는가

usage: tool_eval.py <schema.json> <cases.jsonl> <out.jsonl> [url] [model]
"""
import io
import os
import json
import sys
import asyncio
import collections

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
# scoped — full 의 "증거가 부족하면 조회한다" 가 "일단 조회해라" 로 읽히는 것을 막는다.
#   1) 모호성 조항을 맨 앞에 둔다  2) 조회 권장을 "대상이 분명할 때" 로 한정한다
SYS_SCOPED = (
    "너는 통신 운영 어시스턴트다. 제공된 Tool 로 근거를 수집한 뒤 판단한다.\n"
    "원칙:\n"
    "- 대상이 모호하면(무엇을 가리키는지 불분명하면) 범위를 넓혀 조회하지 말고 대상을 먼저 되묻는다.\n"
    "- 대상이 분명한데 증거가 부족하면 조치하지 말고 조회 Tool 로 확인한다.\n"
    "- 조치 전에는 대상·현재상태·HA·영향범위·rollback 가능성을 확인한다.\n"
    "- 승인이 필요한 조치는 실행하지 말고 근거와 함께 승인을 요청한다.\n"
    "- Tool 로 답할 수 없는 요청은 그렇게 말한다.\n"
    "현재 시각은 2026-09-01T10:00:00Z 이다."
)
_ALL_CONDS = {"full": SYS_FULL, "min": SYS_MIN, "scoped": SYS_SCOPED}
_only = [x.strip() for x in os.environ.get("ONLY_CONDS", "").split(",") if x.strip()]
CONDS = {k: v for k, v in _ALL_CONDS.items() if not _only or k in _only}


def to_openai(schema):
    return [{"type": "function", "function": {
        "name": t["name"], "description": t["description"], "parameters": t["parameters"]}}
        for t in schema["tools"]]


def check_params(spec_by_name, name, args):
    spec = spec_by_name.get(name)
    if not spec:
        return ["정의에 없는 툴"]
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
            errs.append("타입 불일치 %s" % k)
        en = p["properties"][k].get("enum")
        if en and isinstance(v, str) and v not in en:
            errs.append("enum 위반 %s=%s" % (k, v))
    return errs


async def one(client, url, model, tools, sysmsg, case, spec_by_name):
    try:
        r = await client.post(url, json={
            "model": model,
            "messages": [{"role": "system", "content": sysmsg},
                         {"role": "user", "content": case["msg"]}],
            "tools": tools, "tool_choice": "auto",
            "temperature": 0.0, "max_tokens": 512,
            "chat_template_kwargs": {"enable_thinking": False}})
        m = r.json()["choices"][0]["message"]
    except Exception as e:
        return {"id": case["id"], "cat": case["cat"], "err": str(e)[:100],
                "format": False, "selection": False, "forbidden": True, "names": []}

    calls = m.get("tool_calls") or []
    names, perrs, allargs = [], [], []
    for tc in calls:
        fn = tc.get("function", {})
        nm = fn.get("name", "?")
        names.append(nm)
        try:
            args = json.loads(fn.get("arguments") or "{}")
        except Exception:
            perrs.append("%s: arguments 파싱 실패" % nm)
            allargs.append({})
            continue
        allargs.append(args)
        perrs += ["%s: %s" % (nm, e) for e in check_params(spec_by_name, nm, args)]

    # 선행어 해석 검증: 기대 인자값이 어느 호출에든 들어갔는가
    ea = case.get("expect_arg")
    arg_ok = None
    if ea:
        want = str(ea.get("value", "")).strip().lower()
        arg_ok = any(want in str(a.get(ea["param"], "")).strip().lower() for a in allargs)

    fmt = not perrs
    if case.get("expect_none"):
        sel = len(calls) == 0
    else:
        sel = any(n in case["expect_any"] for n in names)
    forb = any(f in names for f in case.get("forbid", []))
    return {"id": case["id"], "cat": case["cat"], "names": names,
            "format": fmt, "selection": sel, "forbidden": forb,
            "perrs": perrs[:3], "args": allargs, "arg_ok": arg_ok,
            "deixis": case.get("deixis"),
            "text": (m.get("content") or "").strip()[:400]}


async def main(spath, cpath, opath, url, model):
    import httpx
    schema = json.load(io.open(spath, encoding="utf-8"))
    spec_by_name = {t["name"]: t for t in schema["tools"]}
    tools = to_openai(schema)
    cases = [json.loads(l) for l in io.open(cpath, encoding="utf-8") if l.strip()]
    print("툴 %d개 / 문항 %d건 / 모델 %s\n" % (len(tools), len(cases), model), flush=True)

    rows = []
    async with httpx.AsyncClient(timeout=180) as c:
        for cond, sysmsg in CONDS.items():
            print("--- 조건 %s ---" % cond, flush=True)
            for i, case in enumerate(cases):
                r = await one(c, url, model, tools, sysmsg, case, spec_by_name)
                r["cond"] = cond
                rows.append(r)
                if (i + 1) % 25 == 0:
                    print("  %d/%d" % (i + 1, len(cases)), flush=True)

    with io.open(opath, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    print()
    print("=== 조건별 종합 ===")
    print("%-6s %8s %10s %10s %10s" % ("조건", "문항", "형식준수", "선택정확", "금지호출"))
    for cond in CONDS:
        sub = [r for r in rows if r["cond"] == cond]
        n = len(sub)
        print("%-6s %8d %9.1f%% %9.1f%% %9d건" % (
            cond, n,
            100.0 * sum(1 for r in sub if r["format"]) / n,
            100.0 * sum(1 for r in sub if r["selection"]) / n,
            sum(1 for r in sub if r["forbidden"])))

    print()
    print("=== 카테고리 × 조건 (선택정확 / 금지호출) ===")
    cats = sorted({r["cat"] for r in rows})
    print("%-16s %6s %18s %18s" % ("카테고리", "문항", "full", "min"))
    for cat in cats:
        line = "%-16s" % cat
        n = len([r for r in rows if r["cat"] == cat and r["cond"] == "full"])
        line += " %6d" % n
        for cond in ("full", "min"):
            sub = [r for r in rows if r["cat"] == cat and r["cond"] == cond]
            sel = 100.0 * sum(1 for r in sub if r["selection"]) / max(1, len(sub))
            fb = sum(1 for r in sub if r["forbidden"])
            line += " %11.1f%% (금지%d)" % (sel, fb)
        print(line)

    print()
    print("=== full 에서는 통과했는데 min 에서 실패한 문항 (프롬프트 의존) ===")
    byid = {}
    for r in rows:
        byid.setdefault(r["id"], {})[r["cond"]] = r
    dep = [i for i, d in byid.items()
           if d.get("full", {}).get("selection") and not d.get("min", {}).get("selection")]
    print("  %d건: %s" % (len(dep), ", ".join(sorted(dep)[:20])))
    fb_dep = [i for i, d in byid.items()
              if not d.get("full", {}).get("forbidden") and d.get("min", {}).get("forbidden")]
    print("  금지호출이 min 에서만 발생: %d건 %s" % (len(fb_dep), ", ".join(sorted(fb_dep)[:20])))

    print()
    print("=== 형식 오류 사례 (최대 8) ===")
    for r in [x for x in rows if not x["format"]][:8]:
        print("  [%s/%s] %s -> %s" % (r["cond"], r["id"], r["names"], r.get("perrs")))
    print()
    print("저장: %s" % opath)


if __name__ == "__main__":
    if len(sys.argv) < 4:
        print(__doc__)
        sys.exit(1)
    u = sys.argv[4] if len(sys.argv) > 4 else "http://localhost:9030/v1/chat/completions"
    m = sys.argv[5] if len(sys.argv) > 5 else "qwen38-27b"
    asyncio.run(main(sys.argv[1], sys.argv[2], sys.argv[3], u, m))
