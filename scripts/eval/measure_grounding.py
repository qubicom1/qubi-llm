# -*- coding: utf-8 -*-
"""판정자 없는 근거성 측정. LLM 을 전혀 쓰지 않는다.

답변에서 검증 가능한 토큰(규격번호·RFC·절번호·값+단위)만 뽑아 컨텍스트에 실재하는지
문자열로 대조한다. 핵심은 인용 범위 한정 — 모델이 [출처 N] 을 달았으면 전체
컨텍스트가 아니라 그 출처 본문에서만 찾는다. 그래야 번호 자체는 컨텍스트에 있지만
엉뚱한 출처에 갖다 붙인 오결합을 잡는다.

[돌연변이 시험 실측 재현율 — 이 지표를 쓰기 전에 반드시 읽을 것]
  컨텍스트에 없는 번호로 날조   97~98%   <- 이것만 신뢰할 수 있다
  단위 오류(ms<->s 등)          87~97%
  수치를 같은 맥락의 다른 값으로   0~6%   <- 거의 못 잡는다
  규격번호를 다른 출처에 오결합     0%    <- 전혀 못 잡는다

  따라서 이 지표는 '충실성'이 아니라 '완전 날조 탐지율'로만 읽어야 한다.
  모델 간 우열 판단에 쓰지 말 것. 실패 원인은 실데이터 컨텍스트(평균 4,552자)에서
  같은 규격번호가 여러 출처에 중복 등장해, 인용 범위를 한정해도 통과해 버리기 때문이다.

설계상 못 잡는 것:
  - 한 출처 안에 값이 여러 개일 때의 오결합 (지연 표에 4ms/10ms 병기 등)
  - 부정 뒤집기 (지원하지 않는다 -> 지원한다)
  - 문자열이 남지 않는 의역

usage:
  measure_grounding.py score  <baseline_*.json> [...]   근거성 측정
  measure_grounding.py mutate <baseline_*.json>         돌연변이 시험(재현율 측정)
"""
import io
import json
import os
import re
import sys
import random
import collections

SRC_SPLIT = re.compile(r"\[출처\s*(\d+)\]")
SENT_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")
SPEC_RE = re.compile(r"(?:3GPP\s+)?T[SR]\s*(\d{2}\.\d{3})", re.I)
RFC_RE = re.compile(r"RFC\s*(\d{3,5})", re.I)
SEC_RE = re.compile(r"§\s*([\d.]+)")
UNITS = r"ms|us|s|dBm|dB|MHz|GHz|kHz|Hz|Mbps|Gbps|kbps|bps|%|개|초|분|시간|bit|byte|KB|MB|GB"
NUM_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(" + UNITS + r")\b", re.I)


def _sq(s):
    return re.sub(r"\s+", "", s)


def split_sources(ctx):
    """컨텍스트를 [출처 N] 단위로 쪼갠다."""
    parts = SRC_SPLIT.split(ctx)
    out = collections.defaultdict(str)
    for i in range(1, len(parts) - 1, 2):
        out[parts[i]] += parts[i + 1]
    return dict(out)


def extract(sent):
    """(종류, 표시용, 대조용 needle, 공백제거대조여부) 목록."""
    got = []
    for m in SPEC_RE.finditer(sent):
        got.append(("규격번호", m.group(0).strip(), m.group(1), False))
    for m in RFC_RE.finditer(sent):
        got.append(("RFC", m.group(0).strip(), m.group(1), False))
    for m in SEC_RE.finditer(sent):
        got.append(("절번호", m.group(0).strip(), m.group(1), False))
    for m in NUM_RE.finditer(sent):
        got.append(("값+단위", m.group(0).strip(), _sq(m.group(1) + m.group(2)), True))
    return got


def scope_for(sent, sources, ctx):
    """문장이 인용을 달았으면 그 출처 본문만, 아니면 전체 컨텍스트."""
    cited = SRC_SPLIT.findall(sent)
    if cited:
        txt = "".join(sources.get(n, "") for n in cited)
        if txt.strip():
            return txt, True
    return ctx, False


def score_item(answer, ctx):
    sources = split_sources(ctx)
    checked = 0
    bad = []
    for sent in SENT_SPLIT.split(answer or ""):
        if not sent.strip():
            continue
        scope, scoped = scope_for(sent, sources, ctx)
        scope_sq = _sq(scope)
        for kind, disp, needle, squeeze in extract(sent):
            checked += 1
            hay = scope_sq if squeeze else scope
            if needle not in hay:
                bad.append({"kind": kind, "tok": disp, "scoped": scoped})
    return checked, bad


def load_items(path):
    d = json.load(io.open(path, encoding="utf-8"))
    for v in d.values():
        if isinstance(v, dict) and "items" in v:
            return v["items"]
    return []


def cmd_score(paths):
    hdr = "%-32s %6s %8s %7s %9s %9s" % ("파일", "답변", "검증대상", "미검증", "미검증율", "인용한정")
    print(hdr)
    for p in paths:
        items = [x for x in load_items(p) if x.get("answer") and x.get("ctx")]
        tot_c = 0
        tot_b = 0
        scoped_hits = 0
        per_kind = collections.Counter()
        n_bad_items = 0
        for it in items:
            c, bad = score_item(it["answer"], it["ctx"])
            tot_c += c
            tot_b += len(bad)
            if bad:
                n_bad_items += 1
            for b in bad:
                per_kind[b["kind"]] += 1
                if b["scoped"]:
                    scoped_hits += 1
        rate = 100.0 * tot_b / tot_c if tot_c else 0.0
        print("%-32s %6d %8d %7d %8.1f%% %9d"
              % (os.path.basename(p)[:32], len(items), tot_c, tot_b, rate, scoped_hits))
        if per_kind:
            print("      종류별: " + " / ".join("%s %d" % (k, v) for k, v in per_kind.most_common()))
        print("      미검증 토큰이 있는 답변: %d/%d = %.1f%%"
              % (n_bad_items, len(items), 100.0 * n_bad_items / max(1, len(items))))


def _ctx_pool(ctx):
    sources = split_sources(ctx)
    specs = {}
    nums = set()
    for n, body in sources.items():
        for m in SPEC_RE.finditer(body):
            specs.setdefault(m.group(1), set()).add(n)
        for m in NUM_RE.finditer(body):
            nums.add((m.group(1), m.group(2)))
    return sources, specs, nums


def cmd_mutate(path, seed=42):
    rnd = random.Random(seed)
    items = [x for x in load_items(path) if x.get("answer") and x.get("ctx")]
    stat = collections.Counter()
    clean = 0
    for it in items:
        ans = it["answer"]
        ctx = it["ctx"]
        c0, bad0 = score_item(ans, ctx)
        if c0 == 0 or bad0:
            continue
        clean += 1
        sources, specs, nums = _ctx_pool(ctx)

        for m in SPEC_RE.finditer(ans):
            here = m.group(1)
            mine = specs.get(here, set())
            others = [s for s, srcs in specs.items() if s != here and not (mine & srcs)]
            if not others:
                continue
            mut = ans[:m.start(1)] + rnd.choice(others) + ans[m.end(1):]
            _, b = score_item(mut, ctx)
            stat["M1_시도"] += 1
            stat["M1_검출"] += 1 if b else 0
            break

        for m in NUM_RE.finditer(ans):
            cur = (m.group(1), m.group(2))
            alt = [x for x in nums if x[1].lower() == cur[1].lower() and x[0] != cur[0]]
            if not alt:
                continue
            mut = ans[:m.start(1)] + rnd.choice(alt)[0] + ans[m.end(1):]
            _, b = score_item(mut, ctx)
            stat["M2_시도"] += 1
            stat["M2_검출"] += 1 if b else 0
            break

        for m in NUM_RE.finditer(ans):
            u = m.group(2).lower()
            if u == "ms":
                alt = "s"
            elif u == "s":
                alt = "ms"
            elif u == "ghz":
                alt = "MHz"
            else:
                alt = "GHz"
            mut = ans[:m.start(2)] + alt + ans[m.end(2):]
            _, b = score_item(mut, ctx)
            stat["M3_시도"] += 1
            stat["M3_검출"] += 1 if b else 0
            break

        for m in SPEC_RE.finditer(ans):
            mut = ans[:m.start(1)] + "99.999" + ans[m.end(1):]
            _, b = score_item(mut, ctx)
            stat["M4_시도"] += 1
            stat["M4_검출"] += 1 if b else 0
            break

    names = {
        "M1": "규격번호를 다른 출처 번호로(오결합)",
        "M2": "수치를 컨텍스트의 다른 수치로",
        "M3": "단위만 변경",
        "M4": "컨텍스트에 없는 번호로",
    }
    print("=== 돌연변이 시험 (재현율) — %s ===" % os.path.basename(path))
    print("  원본이 깨끗한 답변: %d건 (여기에만 오류를 주입)" % clean)
    for k in ("M1", "M2", "M3", "M4"):
        t = stat[k + "_시도"]
        d = stat[k + "_검출"]
        if t == 0:
            print("  %-3s %-34s  대상 없음" % (k, names[k]))
        else:
            print("  %-3s %-34s  %3d/%3d = %5.1f%%" % (k, names[k], d, t, 100.0 * d / t))


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(1)
    if sys.argv[1] == "score":
        cmd_score(sys.argv[2:])
    elif sys.argv[1] == "mutate":
        cmd_mutate(sys.argv[2])
    else:
        print(__doc__)
        sys.exit(1)
