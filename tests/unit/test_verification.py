"""7중 할루시네이션 방지 레이어 단위 테스트 (L2~L6 + L7)."""

from __future__ import annotations

import math
import tempfile
from pathlib import Path

import pytest

from qubi.core.verification.confidence import ConfidenceScorer
from qubi.core.verification.feedback_store import FeedbackStore
from qubi.core.verification.guard import HallucinationGuard
from qubi.core.verification.numerical_verifier import NumericalVerifier
from qubi.core.verification.physics_engine import PhysicsEngine
from qubi.core.verification.release_detector import ReleaseDetector
from qubi.core.verification.spec_consistency import SpecConsistencyChecker


# ======================================================================
# L2: Numerical Verifier
# ======================================================================

class TestNumericalVerifier:
    def test_extracts_frequency_claims(self):
        v = NumericalVerifier()
        claims = v.extract_numerical_claims("5G NR은 3.5 GHz 대역에서 100 MHz 대역폭을 사용합니다.")
        units = {c.unit for c in claims}
        assert "ghz" in units
        assert "mhz" in units
        values = {c.value for c in claims}
        assert 3.5 in values
        assert 100.0 in values

    def test_extracts_power_and_bandwidth(self):
        v = NumericalVerifier()
        text = "송신전력 43 dBm, 안테나 이득 18 dBi, 대역폭 100 MHz에서 -110 dBm 감도"
        claims = v.extract_numerical_claims(text)
        vals = {(c.value, c.unit) for c in claims}
        assert (43.0, "dbm") in vals
        assert (18.0, "dbi") in vals
        assert (100.0, "mhz") in vals
        assert (-110.0, "dbm") in vals

    def test_range_check_flags_out_of_range(self):
        v = NumericalVerifier()
        # 500 GHz는 유효 범위 밖
        result = v.verify_range(500.0, "ghz")
        assert not result.valid
        assert result.issue is not None

    def test_range_check_passes_valid(self):
        v = NumericalVerifier()
        result = v.verify_range(3.5, "ghz")
        assert result.valid

    def test_source_match_detects_mismatch(self):
        v = NumericalVerifier()
        sources = [{"content": "The SSB uses 15 kHz SCS with 20 ms periodicity.", "title": "TS 38.211"}]
        claim = v.extract_numerical_claims("SSB 주기는 200 ms입니다.")[0]
        checked = v.verify_against_sources(claim, sources, tolerance_pct=1.0)
        assert checked.source_match is False

    def test_source_match_succeeds(self):
        v = NumericalVerifier()
        sources = [{"content": "SSB periodicity is 20 ms.", "title": "x"}]
        claim = v.extract_numerical_claims("SSB 주기는 20 ms입니다.")[0]
        checked = v.verify_against_sources(claim, sources, tolerance_pct=1.0)
        assert checked.source_match is True

    def test_verify_all_empty_text(self):
        v = NumericalVerifier()
        report = v.verify_all("")
        assert report.passed
        assert report.score == 1.0

    def test_query_echoed_numerics_skip_source_check(self):
        """질문에 포함된 수치를 답변이 그대로 쓴 건 할루시네이션 아님."""
        v = NumericalVerifier()
        sources = [{"content": "NR FR2 operates at mmWave frequencies.", "title": "TS 38.101"}]
        # 소스에는 28GHz 숫자 없음 — 평소라면 FP 로 감점될 수 있는 경우
        report = v.verify_all(
            "n257 대역은 28 GHz에서 동작합니다.",
            sources,
            query="28GHz mmWave n257 대역 특성은?",
        )
        # 28 GHz 수치는 질문에서 온 것이므로 source_match=None (중립), score=1.0
        hit = next((c for c in report.checks if c.value == 28.0 and c.unit == "ghz"), None)
        assert hit is not None
        assert hit.source_match is None
        assert report.passed
        assert report.score == 1.0

    def test_well_known_band_skips_source_check(self):
        """3.5GHz, 700MHz 같은 상용 대역은 소스 없어도 감점하지 마."""
        v = NumericalVerifier()
        sources = [{"content": "C-band is widely deployed for 5G.", "title": "TR 38.913"}]
        # 질문에는 수치 없지만 3.5GHz 는 상용 상식
        report = v.verify_all(
            "C-band 5G는 3.5 GHz에서 서비스됩니다.",
            sources,
            query="C-band 5G 설명해줘",
        )
        hit = next((c for c in report.checks if c.value == 3.5 and c.unit == "ghz"), None)
        assert hit is not None
        assert hit.source_match is None  # 화이트리스트 → 중립
        assert report.passed
        # 700 MHz 도 동일
        report2 = v.verify_all("Low-band 5G는 700 MHz를 사용합니다.", sources, query="5G 대역?")
        hit2 = next((c for c in report2.checks if c.value == 700.0 and c.unit == "mhz"), None)
        assert hit2 is not None
        assert hit2.source_match is None

    def test_novel_invented_numeric_still_flagged(self):
        """질문에도 없고 상용 대역도 아닌 "만들어낸" 수치는 여전히 플래그."""
        v = NumericalVerifier()
        sources = [{"content": "NR FR2 uses 28 GHz and 39 GHz.", "title": "x"}]
        # 11.7 GHz 는 셀룰러 상용 대역 아님 + 질문에도 없음 + 소스(28/39) 와 스케일 불일치
        report = v.verify_all(
            "NR FR2는 11.7 GHz에서 동작합니다.",
            sources,
            query="NR FR2 대역?",
        )
        flagged = [c for c in report.checks if c.value == 11.7]
        assert flagged, "11.7 GHz should be extracted"
        # 소스와 다른 스케일 → False (mismatch)
        assert any(c.source_match is False for c in flagged)
        assert not report.passed

    def test_scs_standard_values_whitelisted(self):
        """표준 OFDM SCS(15/30/60/120/240/480/960 kHz)는 상식 수치."""
        v = NumericalVerifier()
        sources = [{"content": "NR supports multiple numerologies.", "title": "TS 38.211"}]
        report = v.verify_all("NR SCS는 30 kHz입니다.", sources, query="NR numerology?")
        hit = next((c for c in report.checks if c.value == 30.0 and c.unit == "khz"), None)
        assert hit is not None
        assert hit.source_match is None
        assert report.passed


# ======================================================================
# L3: 3GPP Spec Validator
# ======================================================================

class TestSpecConsistency:
    def test_extracts_valid_spec(self):
        c = SpecConsistencyChecker()
        report = c.verify_all("3GPP TS 38.211에 따르면 SSB는...")
        assert "38.211" in report.valid_specs

    def test_flags_nonexistent_spec(self):
        c = SpecConsistencyChecker()
        # 99.999는 존재하지 않는 시리즈
        report = c.verify_all("TS 99.999에 정의된 바에 따라...")
        # "99.999"는 첫 번째 패턴(TS/TR 명시)으로 매칭됨
        # 그러나 known_specs에 없으므로 invalid
        assert "99.999" in report.invalid_specs or len(report.valid_specs) == 0

    def test_both_valid_and_invalid(self):
        c = SpecConsistencyChecker()
        report = c.verify_all("TS 38.211과 TR 99.999를 참조")
        assert "38.211" in report.valid_specs

    def test_no_spec_references_passes(self):
        c = SpecConsistencyChecker()
        report = c.verify_all("일반적인 5G 설명입니다.")
        assert report.passed
        assert report.score == 1.0

    def test_nr_band_validation(self):
        c = SpecConsistencyChecker()
        # n78 밴드는 3.3~3.8 GHz
        good = c.validate_band_info("n78", 3500.0)
        assert good.compliant
        bad = c.validate_band_info("n78", 700.0)
        assert not bad.compliant

    def test_unknown_band(self):
        c = SpecConsistencyChecker()
        result = c.validate_band_info("n999", 3500.0)
        assert not result.compliant

    def test_extracts_acronyms(self):
        c = SpecConsistencyChecker()
        acronyms = c.extract_acronyms("NR에서 PDCCH, PDSCH, SSB를 사용합니다. LTE-Advanced도 참고.")
        # PDCCH, PDSCH, SSB, LTE-Advanced 포함
        assert "PDCCH" in acronyms
        assert "PDSCH" in acronyms
        assert "SSB" in acronyms

    def test_validates_known_acronyms(self):
        c = SpecConsistencyChecker()
        checks = c.validate_acronyms("SSB는 PDCCH와 PDSCH를 조율합니다.")
        # 모두 공식 약어이므로 known=True
        assert all(chk.known for chk in checks)

    def test_flags_unknown_acronym(self):
        c = SpecConsistencyChecker()
        # "LBWP"는 존재하지 않는 약어
        checks = c.validate_acronyms("NR에서 LBWP를 활용합니다.")
        lbwp = next((chk for chk in checks if chk.acronym == "LBWP"), None)
        assert lbwp is not None, "LBWP should be extracted"
        assert not lbwp.known

    def test_verify_all_with_unknown_acronym(self):
        c = SpecConsistencyChecker()
        report = c.verify_all("TS 38.211에 따르면 SSB와 LBWP를 사용합니다.")
        assert "38.211" in report.valid_specs
        assert "SSB" in report.known_acronyms
        assert "LBWP" in report.unknown_acronyms
        assert not report.passed  # 미확인 약어 때문에 실패

    def test_ignores_common_words(self):
        c = SpecConsistencyChecker()
        checks = c.validate_acronyms("The API is reliable. AI helps.")
        # THE/AI는 화이트리스트 제외 또는 포함 (AI는 실제 약어)
        names = {c.acronym.upper() for c in checks}
        assert "THE" not in names  # 일반 단어는 false positive 제외

    def test_ignores_bandwidth_tokens(self):
        c = SpecConsistencyChecker()
        # 20M, 400M 같은 대역폭은 약어가 아님
        acronyms = c.extract_acronyms("LTE-A uses 20M and NR uses 400M bandwidth.")
        assert "20M" not in acronyms
        assert "400M" not in acronyms
        # LTE, NR 같은 정상 약어는 여전히 추출됨
        assert "LTE-A" in acronyms or "LTE" in acronyms
        assert "NR" not in acronyms  # 2자는 정규식상 추출 안됨 (기존 동작)

    def test_slash_joined_acronyms_split_and_validated(self):
        """PDSCH/PSSCH 같은 병렬 약어는 각 조각이 유효하면 known=True."""
        from qubi.core.verification.acronym_registry import is_known_acronym
        assert is_known_acronym("PDSCH/PSSCH")
        assert is_known_acronym("PDCCH/PUCCH")
        assert is_known_acronym("UL/DL")
        # 한 조각이라도 미등록이면 False
        assert not is_known_acronym("PDSCH/XYZZZ")

    def test_hyphen_variant_equivalence(self):
        """DM-RS 는 DMRS 와 동일 약어로 인식되어야 함."""
        from qubi.core.verification.acronym_registry import is_known_acronym
        assert is_known_acronym("DM-RS")   # ↔ DMRS (등록됨)
        assert is_known_acronym("DMRS")
        assert is_known_acronym("PT-RS")   # ↔ PTRS (등록됨)
        assert is_known_acronym("CSI-RS")  # 원형 그대로 등록됨
        # 내부 하이픈 제거 변종이 아예 없으면 False
        assert not is_known_acronym("ZZ-ZZ")

    def test_rf_engineering_general_terms(self):
        """RF/전파/신호처리 일반 용어가 유효 약어로 등록됨."""
        from qubi.core.verification.acronym_registry import is_known_acronym
        for t in ["LBW", "ICI", "ISI", "LOS", "NLOS", "PAPR", "EVM", "LNA", "AWGN"]:
            assert is_known_acronym(t), f"{t} should be known"


# ======================================================================
# L4: Physics Engine
# ======================================================================

class TestPhysicsEngine:
    def test_shannon_upper_bound(self):
        p = PhysicsEngine()
        # B=100 MHz, SNR=20 dB → ~665 Mbps 상한
        check = p.verify_shannon_capacity(100.0, 20.0, 500.0)
        assert check.valid

    def test_shannon_violation(self):
        p = PhysicsEngine()
        # B=100 MHz, SNR=20 dB → 상한 약 665 Mbps; 주장 2000 Mbps는 위배
        check = p.verify_shannon_capacity(100.0, 20.0, 2000.0)
        assert not check.valid

    def test_friis_valid(self):
        p = PhysicsEngine()
        # Pt=43 dBm, f=2 GHz, d=1 km → FSPL ≈ 98.4 dB, Pr ≈ -55.4 dBm
        check = p.verify_friis_transmission(2.0, 1.0, 43.0, -55.0)
        assert check.valid

    def test_friis_invalid(self):
        p = PhysicsEngine()
        check = p.verify_friis_transmission(2.0, 1.0, 43.0, 20.0)  # 수신이 송신보다 세면 위배
        assert not check.valid

    def test_path_loss_below_fspl(self):
        p = PhysicsEngine()
        # 2 GHz, 1 km → FSPL ≈ 98 dB; 주장 30 dB는 물리 위배
        check = p.verify_path_loss("cost231", 2000.0, 1000.0, 30.0)
        assert not check.valid

    def test_path_loss_reasonable(self):
        p = PhysicsEngine()
        check = p.verify_path_loss("free_space", 2000.0, 1000.0, 100.0)
        assert check.valid


# ======================================================================
# L5: Confidence Scorer
# ======================================================================

class TestConfidenceScorer:
    def test_high_confidence_scenario(self):
        s = ConfidenceScorer()
        sources = [{"relevance_score": 0.9} for _ in range(5)]
        score = s.calculate(
            sources=sources, l2_score=1.0, l3_score=1.0, l4_score=1.0,
            fallback=False, answer_length=500,
        )
        assert score.overall >= 85
        assert score.grade == "A"

    def test_fallback_penalty(self):
        s = ConfidenceScorer()
        sources = [{"relevance_score": 0.9} for _ in range(5)]
        with_fb = s.calculate(sources=sources, l2_score=1.0, l3_score=1.0,
                              l4_score=1.0, fallback=True, answer_length=500)
        without_fb = s.calculate(sources=sources, l2_score=1.0, l3_score=1.0,
                                 l4_score=1.0, fallback=False, answer_length=500)
        assert with_fb.overall < without_fb.overall

    def test_empty_sources_low_score(self):
        s = ConfidenceScorer()
        score = s.calculate(sources=[], l2_score=1.0, l3_score=1.0, l4_score=1.0,
                            fallback=True, answer_length=30)
        assert score.overall < 55
        assert score.grade in {"D", "F", "C"}

    def test_grade_boundaries(self):
        s = ConfidenceScorer()
        assert s.assign_grade(90) == "A"
        assert s.assign_grade(75) == "B"
        assert s.assign_grade(60) == "C"
        assert s.assign_grade(45) == "D"
        assert s.assign_grade(20) == "F"


# ======================================================================
# L6: Release Detector
# ======================================================================

class TestReleaseDetector:
    def test_detects_explicit_release(self):
        d = ReleaseDetector()
        info = d.detect("이 기능은 Rel-17에서 도입되었습니다.", [])
        assert info.release == "Rel-17"
        assert info.explicit

    def test_infers_from_spec_sources(self):
        d = ReleaseDetector()
        sources = [{"spec": "3GPP TS 38.211", "content": ""}]
        info = d.detect("SSB 설명...", sources)
        assert info.release.startswith("Rel-")
        assert not info.explicit

    def test_unknown_when_no_info(self):
        d = ReleaseDetector()
        info = d.detect("일반적인 설명", [])
        assert info.release == "unknown"


# ======================================================================
# L7: Feedback Store
# ======================================================================

class TestFeedbackStore:
    def test_record_and_query(self, tmp_path):
        db = tmp_path / "feedback_test.db"
        store = FeedbackStore(db_path=db)
        rec = store.record(
            user="alice", query="SSB 주기?", answer="20 ms",
            rating="good", reason="정확함",
        )
        assert rec.feedback_id
        recent = store.list_recent(limit=10)
        assert len(recent) == 1
        assert recent[0].user == "alice"

    def test_invalid_rating_rejected(self, tmp_path):
        store = FeedbackStore(db_path=tmp_path / "fb.db")
        with pytest.raises(ValueError):
            store.record(user="x", query="", answer="", rating="nonsense")

    def test_stats(self, tmp_path):
        store = FeedbackStore(db_path=tmp_path / "fb.db")
        store.record(user="a", query="q", answer="a", rating="good")
        store.record(user="b", query="q", answer="a", rating="incorrect")
        stats = store.stats()
        assert stats["total"] == 2
        assert stats["by_rating"].get("good") == 1
        assert stats["by_rating"].get("incorrect") == 1


# ======================================================================
# Orchestrator
# ======================================================================

class TestHallucinationGuard:
    def test_full_run_returns_all_layers(self):
        g = HallucinationGuard()
        answer = "5G NR TS 38.211에 따르면 SSB는 20 ms 주기로 송신됩니다."
        sources = [{"spec": "3GPP TS 38.211", "content": "SSB periodicity is 20 ms.",
                    "title": "Synchronization", "relevance_score": 0.85}]
        result = g.verify(query="SSB 주기", answer=answer, sources=sources, fallback=False)
        for layer in ("L1", "L2", "L3", "L4", "L5", "L6", "L7"):
            assert layer in result
        assert result["L1"]["source_count"] == 1
        assert "38.211" in result["L3"]["valid_specs"]
        assert result["L5"]["overall"] > 0

    def test_empty_answer_returns_empty_result(self):
        g = HallucinationGuard()
        result = g.verify(query="q", answer="", sources=[], fallback=False)
        # 빈 answer → 모든 레이어 기본값
        assert result["L1"]["passed"] is False
