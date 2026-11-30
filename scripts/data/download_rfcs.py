#!/usr/bin/env python3
"""IETF RFC 대량 다운로드.

통신 분야와 관련된 주요 RFC를 rfc-editor.org 에서 평문(.txt) 형식으로 수집한다.
rfc-editor.org 은 고정 URL(https://www.rfc-editor.org/rfc/rfcNNNN.txt)을 제공하므로
안정적. 10초 간격은 필요 없고 1초면 충분 (동일 서버, 평문).

Usage:
    python3 scripts/data/download_rfcs.py
"""

from __future__ import annotations

import logging
import sys
import time
from pathlib import Path
from urllib.request import Request, urlopen

PROJECT_ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = PROJECT_ROOT / "data" / "raw" / "ietf"
USER_AGENT = "QubiLLM/1.0 (+https://github.com/qubicom; research)"
BASE = "https://www.rfc-editor.org/rfc/rfc{n}.txt"

# ----------------------------------------------------------------------
# 통신 분야 핵심 RFC 목록 (카테고리별)
# ----------------------------------------------------------------------
RFCS: dict[str, list[int]] = {
    # ── IP & 라우팅 ──
    "ip_routing": [
        791, 792, 793, 768, 826, 2460, 8200,   # IP/ICMP/TCP/UDP/ARP/IPv6
        1918, 4193,                              # 사설 IP
        4271, 5492, 4760, 6793, 7911, 8212,    # BGP
        2328, 5340,                              # OSPF v2/v3
        1195, 5308,                              # IS-IS
        7950, 6241,                              # NETCONF/YANG
        2453, 2080,                              # RIP
        3031, 3032, 5036,                        # MPLS
        7348, 8926,                              # VXLAN / Geneve
        2858,                                    # BGP multi-protocol
    ],
    # ── Transport ──
    "transport": [
        7323, 5681, 5682, 6582, 8312,          # TCP 확장/혼잡제어
        6298,                                    # RTO
        2018,                                    # SACK
        4960,                                    # SCTP
        6347, 9147,                              # DTLS 1.2 / 1.3
        8446,                                    # TLS 1.3
        5246,                                    # TLS 1.2
        9000, 9001, 9002, 8999, 9369, 9221,    # QUIC core
        9114, 9204,                              # HTTP/3, QPACK
    ],
    # ── HTTP ──
    "http": [
        9110, 9111, 9112, 9113,                 # HTTP core + HTTP/1.1 + HTTP/2
        7540,                                    # HTTP/2 (legacy)
        7541,                                    # HPACK
        6455,                                    # WebSocket
        6265,                                    # Cookies
        7230, 7231, 7232, 7233, 7234, 7235,    # HTTP legacy suite
        3986,                                    # URI
    ],
    # ── SIP/VoIP/IMS ──
    "sip_voip_ims": [
        3261, 3262, 3263, 3264, 3265,           # SIP core
        3311, 3326, 3515, 3891, 3892, 4028,
        4566,                                    # SDP
        3550, 3551, 3711,                        # RTP / SRTP
        3389,                                    # Comfort noise
        4585,                                    # AVPF
        5761,                                    # RTCP mux
        7118,                                    # SIP over WebSocket
        8445,                                    # ICE
        5389, 8489,                              # STUN
        5766, 8656,                              # TURN
        3263,                                    # SIP SRV
        4474, 8224,                              # STIR
    ],
    # ── Diameter/AAA ──
    "aaa_diameter": [
        6733, 7155, 5729,                        # Diameter base
        4005, 4006, 5778,
        2865, 2866, 3579,                        # RADIUS
    ],
    # ── Mobility & GTP (GTP 자체는 3GPP 스펙이지만 관련 IETF) ──
    "mobility": [
        5213, 5844, 6275,                        # PMIPv6, Mobile IPv6
        3543,
        4861, 4862, 6059,                        # IPv6 ND / autoconf
    ],
    # ── Routing & SDN ──
    "sdn_routing": [
        8402,                                    # SR arch
        8660, 8661, 8663,                        # SR with MPLS / IS-IS / OSPF
        8986, 9256,                              # SRv6
        7752, 9552,                              # BGP-LS
        8345,                                    # YANG topology
        6020,                                    # YANG
        7951,                                    # JSON encoding of YANG
    ],
    # ── DNS ──
    "dns": [
        1034, 1035, 2181,
        7766, 8484, 8499,                        # DoT/DoH
        9460,                                    # SVCB/HTTPS RR
        3596,                                    # IPv6 DNS
        1995, 1996, 2136,                        # Zone update
        4033, 4034, 4035,                        # DNSSEC
        6891,                                    # EDNS0
    ],
    # ── Multicast/QoS/Real-time ──
    "qos_multicast": [
        2474, 2475, 3260,                        # DiffServ
        2205, 2210,                              # RSVP
        3376, 4604,                              # IGMPv3/v4
        4601,                                    # PIM-SM
        3031,                                    # MPLS arch (dup OK)
        2597, 3246,                              # DSCP AF / EF
    ],
    # ── Security/Authentication ──
    "security": [
        5280,                                    # X.509
        4301, 4303, 4302, 7296,                  # IPsec / IKEv2
        6749, 6819, 8252, 9068,                  # OAuth 2.0 + profiles
        7519, 7515, 7516, 7517,                  # JWT / JWS / JWE / JWK
        8555,                                    # ACME
        5869,                                    # HKDF
        5090,                                    # EAP-GPSK
        5216,                                    # EAP-TLS
        5448, 5998,                              # EAP-AKA'
    ],
    # ── SNMP/NetOps ──
    "netops": [
        3411, 3412, 3413, 3414, 3415, 3416, 3417, 3418,  # SNMPv3
        8040,                                     # RESTCONF
        6020,                                     # YANG (dup)
    ],
    # ── IoT/LPWAN ──
    "iot_lpwan": [
        7252,                                    # CoAP
        7959, 7967, 8323, 8974,
        6282,                                    # 6LoWPAN HC
        6550,                                    # RPL
        9023,                                    # SCHC over LoRaWAN
        8724,                                    # SCHC
    ],
    # ── Time Sync (PTP-adjacent) ──
    "time_sync": [
        5905,                                    # NTPv4
        8573,                                    # NTP security
    ],
}


def collect_rfc_numbers() -> list[int]:
    nums: set[int] = set()
    for lst in RFCS.values():
        nums.update(lst)
    return sorted(nums)


def download_one(n: int, out: Path, log: logging.Logger) -> bool:
    url = BASE.format(n=n)
    out_path = out / f"rfc{n}.txt"
    if out_path.exists() and out_path.stat().st_size > 500:
        return True
    try:
        req = Request(url, headers={"User-Agent": USER_AGENT})
        with urlopen(req, timeout=30) as resp:
            data = resp.read()
        if len(data) < 500:
            log.warning("rfc%d too small (%d bytes) — skip", n, len(data))
            return False
        out_path.write_bytes(data)
        return True
    except Exception as e:
        log.warning("rfc%d failed: %s", n, e)
        return False


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=[
            logging.FileHandler(PROJECT_ROOT / "logs" / "rfc_download.log", encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
    )
    log = logging.getLogger("rfc")
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    nums = collect_rfc_numbers()
    log.info("대상 RFC: %d개", len(nums))
    ok = 0
    t0 = time.time()
    for i, n in enumerate(nums, 1):
        success = download_one(n, OUT_DIR, log)
        if success:
            ok += 1
        if i % 20 == 0:
            log.info("progress %d/%d (ok=%d, elapsed=%.0fs)", i, len(nums), ok, time.time() - t0)
        # 부하 분산: 0.25s 간격 (1RPS 근처, 부담 적음)
        time.sleep(0.25)
    log.info("DONE: %d/%d RFCs, elapsed=%.1fs", ok, len(nums), time.time() - t0)
    return 0 if ok >= len(nums) * 0.7 else 1


if __name__ == "__main__":
    raise SystemExit(main())
