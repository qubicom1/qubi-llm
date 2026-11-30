"""Qubi-LLM 자동 품질 모니터링 및 자가개선 모듈.

- quality_monitor: 모든 Q/A의 신뢰도를 SQLite에 로깅·집계
- gap_analyzer: 저신뢰 답변에서 누락 규격·주제 추출
- auto_enricher: 자동 크롤 + 인덱싱 (daily cron)
- query_learner: 실패 쿼리 → 약어 매핑 학습
- retrain_trigger: 월간 평균 체크 → QLoRA 재학습 추천/실행
"""
