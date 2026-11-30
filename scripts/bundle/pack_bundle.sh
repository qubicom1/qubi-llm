#!/usr/bin/env bash
# 번들 전송 패키징 — tar→zstd→gpg(AES-256) 스트리밍(중간파일 없음). 강력 랜덤 패스프레이즈(600).
set -eo pipefail
BUNDLE_PARENT=${BUNDLE_PARENT:?번들 폴더가 있는 상위 디렉터리를 BUNDLE_PARENT 로 주세요}
cd "$BUNDLE_PARENT" || exit 1
BUNDLE=qubi-rag-bundle
KEY=${BUNDLE_KEY_FILE:-$HOME/qubi-bundle-key.txt}                       # 홈(데이터 dir 밖) 에 분리 보관
OUT=${OUT:-$BUNDLE_PARENT/qubi-rag-bundle.tar.zst.gpg}
LOG=logs/pack_bundle.log
say(){ echo "[$(date +%H:%M:%S)] $*" >> "$LOG"; }
: > "$LOG"; echo RUNNING > /tmp/pack_bundle_state
say "=== 번들 패키징 시작 ==="
# 1) 강력 랜덤 패스프레이즈 (화면/로그 노출 금지)
if [ ! -s "$KEY" ]; then
  ( umask 077; openssl rand -base64 48 > "$KEY" ); chmod 600 "$KEY"
  say "패스프레이즈 생성 → $KEY (chmod 600, 값은 미출력)"
else
  say "기존 키 재사용: $KEY"
fi
# 2) 스트리밍 압축+암호화 (중간 파일 없음)
say "압축+암호화 스트림 (tar → zstd -9 -T0 → gpg AES256)"
tar -C "$BUNDLE_PARENT" -cf - "$BUNDLE" \
  | zstd -9 -T0 \
  | gpg --batch --yes --pinentry-mode loopback --passphrase-file "$KEY" \
        -c --cipher-algo AES256 -o "$OUT"
say "산출물: $OUT ($(du -h "$OUT" | cut -f1))"
# 3) 무결성 체크섬
( cd "$BUNDLE_PARENT" && sha256sum "$(basename "$OUT")" > "$(basename "$OUT").sha256" )
say "sha256: $(cut -d" " -f1 "$OUT.sha256")"
# 4) 해제 안내서
cat > "$BUNDLE_PARENT/qubi-rag-bundle_UNPACK.txt" <<'EOF'
Qubi RAG 번들 — 복호화 + 해제 절차
====================================
파일: qubi-rag-bundle.tar.zst.gpg  (AES-256, gpg symmetric)
     qubi-rag-bundle.tar.zst.gpg.sha256  (무결성)

1) 무결성 확인:
   sha256sum -c qubi-rag-bundle.tar.zst.gpg.sha256

2) 복호화 + 해제 (KEY 파일 필요 — 별도 안전채널로 수령):
   gpg --batch --pinentry-mode loopback --passphrase-file <KEY파일> \
       -d qubi-rag-bundle.tar.zst.gpg | zstd -d | tar -C /opt/qubi -xf -

3) 기동:
   /opt/qubi/qubi-rag-bundle/README_DEPLOY.md 참고
   (PY=<python> GPU=0 /opt/qubi/qubi-rag-bundle/start_service.sh)

보안:
 - KEY(패스프레이즈)는 번들과 분리된 안전 채널로 전달. 분실 시 복호화 불가.
 - at-rest 는 대상 박스에서 LUKS/BitLocker + TPM 봉인 볼륨 권장.
EOF
say "해제 안내서: qubi-rag-bundle_UNPACK.txt"
echo DONE > /tmp/pack_bundle_state
say "=== 완료 ==="
