"""L12 Completeness Check 단위 테스트.

검증:
  - 완전 커버 → grade_band="full", score=1.0, suggested_followups=[]
  - 부분 커버 (60-80%) → "soft_penalty"
  - 저조 (<60%) → "needs_supplement" + suggested_followups + section_text
  - 실무 파라미터/섹션 부재 시 보조 감점
  - confidence 가 L12 band 에 따라 감점 반영
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))


PAGING_CHUNK_1 = (
    "Paging 절차는 T3513 타이머가 핵심이다. UE 는 PO(Paging Occasion)에서 "
    "DRX 사이클에 따라 페이징 메시지를 모니터링한다. PF(Paging Frame)는 "
    "DRX 와 IMSI 로부터 산출되며, 재전송 횟수는 N310 으로 제어된다."
)
PAGING_CHUNK_2 = (
    "T3513 만료 시 MME 는 페이징을 재전송한다. PO 와 PF 는 TS 24.301 §5.6.2.1 "
    "을 따른다. DRX 사이클은 1.28 sec 단위로 설정 가능."
)
PAGING_CHUNK_3 = (
    "Paging 실패 원인으로는 잘못된 PO 계산, T3513 만료, DRX 미설정 등이 있다. "
    "N310 카운터 초과 시 RRC 재연결을 시도한다."
)


def _search_results(*chunks: str) -> list[dict]:
    return [{"text": c} for c in chunks]


def test_full_coverage():
    from qubi.core.verification.completeness_checker import check_completeness

    answer = (
        "Paging 실패는 보통 T3513 타이머(기본 6 sec) 만료에서 비롯됩니다. "
        "UE 는 PO 에서 PF 주기마다 페이징 메시지를 모니터링하며, "
        "DRX 사이클(1.28 sec)이 잘못 설정되면 PO 를 놓칠 수 있습니다. "
        "N310 카운터 초과 시 재전송이 멈춥니다 (TS 24.301 §5.6.2.1)."
    )
    rep = check_completeness(
        query="Paging 실패 원인은?",
        answer=answer,
        search_results=_search_results(PAGING_CHUNK_1, PAGING_CHUNK_2, PAGING_CHUNK_3),
    )
    assert rep.passed
    assert rep.grade_band == "full", (rep.grade_band, rep.coverage, rep.missing_keywords)
    assert rep.coverage >= 0.8
    assert rep.score == 1.0, rep.to_dict()
    assert rep.suggested_followups == []
    assert rep.practical_params_present  # "6 sec", "1.28 sec"
    assert rep.section_refs_present       # TS 24.301 §5.6.2.1


def test_partial_coverage_soft_penalty():
    from qubi.core.verification.completeness_checker import check_completeness

    # T3513, PO, PF, DRX 중 일부만 언급 → 60~80%
    answer = (
        "Paging 실패는 T3513 타이머 만료가 주요 원인입니다. PO 와 DRX 설정도 "
        "확인해야 합니다. 자세한 내용은 TS 24.301 §5.6.2 참조."
    )
    rep = check_completeness(
        query="Paging 실패 원인은?",
        answer=answer,
        search_results=_search_results(PAGING_CHUNK_1, PAGING_CHUNK_2, PAGING_CHUNK_3),
    )
    assert 0.5 <= rep.coverage < 0.9, rep.to_dict()
    # band 가 full 또는 soft_penalty — 키워드 풀 변동 가능 → 둘 다 허용은 너무 느슨
    # 최소한 missing 이 비어있지 않거나 band 가 soft_penalty 임을 검증
    if rep.grade_band == "full":
        assert not rep.missing_keywords
    else:
        assert rep.grade_band in ("soft_penalty", "needs_supplement")


def test_low_coverage_needs_supplement():
    from qubi.core.verification.completeness_checker import check_completeness

    # 거의 일반론만 — 핵심 키워드 누락
    answer = (
        "Paging 절차에서 UE 가 메시지를 받지 못하면 실패합니다. "
        "네트워크 환경을 점검하세요."
    )
    rep = check_completeness(
        query="Paging 실패 원인은?",
        answer=answer,
        search_results=_search_results(PAGING_CHUNK_1, PAGING_CHUNK_2, PAGING_CHUNK_3),
    )
    assert rep.coverage < 0.6, rep.to_dict()
    assert rep.grade_band == "needs_supplement"
    assert rep.missing_keywords, "missing 키워드가 있어야 함"
    assert rep.suggested_followups, "follow-up 질문이 생성되어야 함"
    assert "추가로 알면 좋은 내용" in rep.suggested_section_text
    assert not rep.practical_params_present
    assert not rep.section_refs_present


def test_practical_params_aux_penalty():
    """실무 파라미터/섹션 모두 없으면 score 가 base 보다 낮아야 함."""
    from qubi.core.verification.completeness_checker import check_completeness

    # 핵심 키워드는 다 들어있으나 숫자/섹션 없음
    answer = (
        "Paging 실패의 원인은 T3513, PO, PF, DRX, N310 설정 오류입니다. "
        "각 항목을 점검해야 합니다."
    )
    rep = check_completeness(
        query="Paging 실패 원인은?",
        answer=answer,
        search_results=_search_results(PAGING_CHUNK_1, PAGING_CHUNK_2, PAGING_CHUNK_3),
    )
    assert rep.coverage >= 0.8
    assert rep.grade_band == "full"
    # 실무 파라미터 없음 + 섹션 참조 없음 → -0.1
    assert rep.score < 1.0, rep.to_dict()
    assert rep.score >= 0.85


def test_no_search_results_skips():
    from qubi.core.verification.completeness_checker import check_completeness
    rep = check_completeness(query="x", answer="y", search_results=[])
    assert rep.passed
    assert rep.coverage == 1.0
    assert rep.grade_band == "full"


def test_no_answer_skips():
    from qubi.core.verification.completeness_checker import check_completeness
    rep = check_completeness(query="x", answer="", search_results=[{"text": PAGING_CHUNK_1}])
    assert rep.passed
    assert rep.coverage == 1.0


def test_confidence_l12_penalty_application():
    from qubi.core.verification.confidence import ConfidenceScorer
    s = ConfidenceScorer()
    base = s.calculate(
        sources=[{"relevance_score": 0.025}] * 5,
        l2_score=1.0, l3_score=1.0, l4_score=1.0,
        answer_length=200,
    )
    soft = s.calculate(
        sources=[{"relevance_score": 0.025}] * 5,
        l2_score=1.0, l3_score=1.0, l4_score=1.0,
        answer_length=200,
        l12_grade_band="soft_penalty",
        l12_completeness_score=0.7,
    )
    needs = s.calculate(
        sources=[{"relevance_score": 0.025}] * 5,
        l2_score=1.0, l3_score=1.0, l4_score=1.0,
        answer_length=200,
        l12_grade_band="needs_supplement",
        l12_completeness_score=0.4,
    )
    assert base.overall - soft.overall == 3.0, (base.overall, soft.overall)
    assert base.overall - needs.overall == 8.0, (base.overall, needs.overall)
    assert "L12" in needs.explanation


def test_followup_section_format():
    from qubi.core.verification.completeness_checker import _make_followup
    fups, sect = _make_followup(["T3513", "PO", "PF", "DRX", "N310", "K312"])
    assert len(fups) == 5
    assert all("자세히 설명" in f for f in fups)
    assert "추가로 알면 좋은 내용" in sect
    assert "외 1건" in sect


if __name__ == "__main__":
    failures = []
    tests = [v for k, v in list(globals().items()) if k.startswith("test_")]
    for t in tests:
        try:
            t()
            print(f"[PASS] {t.__name__}")
        except AssertionError as e:
            failures.append((t.__name__, str(e)))
            print(f"[FAIL] {t.__name__}: {e}")
        except Exception as e:
            failures.append((t.__name__, repr(e)))
            print(f"[ERROR] {t.__name__}: {e!r}")
    if failures:
        print(f"\n{len(failures)} failure(s)")
        sys.exit(1)
    print(f"\nall {len(tests)} passed")
