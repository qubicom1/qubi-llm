"""문서 크롤러 - 3GPP FTP, IETF RFC, ITU-R, O-RAN, arXiv, 뉴스, 벤더 블로그 수집.

3GPP FTP 서버에서 TS 38.xxx, TS 23.xxx, TS 36.xxx (Release 15~18) PDF를 크롤링하고,
IETF RFC, ITU-R IMT-2030(6G), O-RAN Alliance 규격, arXiv 6G 논문,
통신 뉴스(Light Reading, Fierce Wireless 등), 벤더 기술 블로그를 수집한다.
"""

from __future__ import annotations

import asyncio
import ftplib
import hashlib
import json
import logging
import random
import re
import time
import urllib.robotparser
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urljoin, urlparse

logger = logging.getLogger(__name__)

# ─── 크롤 에러 전용 파일 로거 ──────────────────────────────────
_error_logger = logging.getLogger("qubi.crawl_errors")

# Chrome User-Agent
CHROME_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

# 403 회피용 UA 풀 — 한국 뉴스 사이트 일부가 기본 Chrome UA 를 봇으로 판정하는 경우 대비.
# `_pick_ua()` 가 무작위 1개 선택. robots.txt 는 여전히 준수.
USER_AGENT_POOL = [
    CHROME_UA,
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.1 Safari/605.1.15",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:121.0) Gecko/20100101 Firefox/121.0",
    "Mozilla/5.0 (X11; Linux x86_64; rv:121.0) Gecko/20100101 Firefox/121.0",
    "Mozilla/5.0 (iPad; CPU OS 17_1 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.1 Mobile/15E148 Safari/604.1",
]


def _pick_ua() -> str:
    """무작위 UA 1개 선택 (403 회피용)."""
    return random.choice(USER_AGENT_POOL)

# 3GPP FTP 서버 정보
_3GPP_FTP_HOST = "ftp.3gpp.org"
_3GPP_SPEC_BASE = "/Specs/archive"

# 수집 대상 시리즈
_TARGET_SERIES = {
    "38": "5G NR (TS 38.xxx)",
    "23": "System Architecture (TS 23.xxx)",
    "36": "LTE (TS 36.xxx)",
}

# Release 15~18 버전 매핑 (major version prefix)
_RELEASE_VERSION_MAP = {
    15: "15.",
    16: "16.",
    17: "17.",
    18: "18.",
}

# 핵심 3GPP 규격 번호 목록
CORE_3GPP_SPECS = {
    # TS 38.xxx - 5G NR
    "38.201", "38.202", "38.211", "38.212", "38.213", "38.214", "38.215",
    "38.300", "38.304", "38.306", "38.321", "38.322", "38.323", "38.331",
    "38.401", "38.410", "38.413", "38.415", "38.420", "38.423", "38.425",
    "38.104", "38.133", "38.141", "38.174",
    "38.470", "38.471", "38.472", "38.473", "38.474",
    "38.460", "38.461", "38.462", "38.463",
    # TS 23.xxx - System Architecture
    "23.501", "23.502", "23.503", "23.228", "23.401", "23.060",
    "23.288", "23.256", "23.247", "23.548",
    # TS 36.xxx - LTE
    "36.211", "36.212", "36.213", "36.214", "36.300", "36.304",
    "36.321", "36.322", "36.323", "36.331", "36.401", "36.413",
    "36.104", "36.133", "36.141",
}

# 핵심 IETF RFC 목록 (통신 관련)
CORE_IETF_RFCS = [
    # HTTP/2, HTTP/3, QUIC
    7540, 9000, 9001, 9110, 9114,
    # TLS, DTLS
    8446, 9147,
    # SIP/RTP/SDP
    3261, 3550, 4566, 3264,
    # GTP, Diameter
    6733,
    # IPv6
    8200, 4291,
    # DNS
    1035, 8484,
    # SCTP
    9260,
    # MPLS
    3031, 3032,
    # Segment Routing
    8402, 8660,
    # Network Slicing / SDN
    7426, 8453,
    # YANG / NETCONF
    6241, 7950,
]

# ─── ITU-R IMT-2030 (6G) 관련 문서 ─────────────────────────────
ITU_R_DOCUMENTS = [
    # IMT-2030 Framework (6G)
    {"id": "M.2160", "title": "IMT-2030 Framework", "type": "recommendation"},
    {"id": "M.2083", "title": "IMT Vision - Framework and overall objectives of the future development of IMT for 2020 and beyond", "type": "recommendation"},
    {"id": "M.2150", "title": "Detailed specifications of the radio interfaces of IMT-2020", "type": "recommendation"},
    {"id": "M.2161", "title": "IMT-2030 usage scenarios and key capabilities", "type": "recommendation"},
    # IMT-2030 Reports — 6G core reference set
    {"id": "M.2516", "title": "Future technology trends of terrestrial IMT systems towards 2030 and beyond", "type": "report"},
    {"id": "M.2517", "title": "Vision and requirements related to the future of IMT", "type": "report"},
    {"id": "M.2518", "title": "Future technology trends towards 2030 and beyond", "type": "report"},
    {"id": "M.2519", "title": "Technology trends for IMT-2030", "type": "report"},
    # Additional 6G / IMT-2030 references
    {"id": "M.2320", "title": "Future technology trends of terrestrial IMT systems", "type": "report"},
    {"id": "M.2370", "title": "IMT traffic estimates for the years 2020 to 2030", "type": "report"},
    {"id": "M.2441", "title": "Emerging usage of the terrestrial component of IMT", "type": "report"},
    {"id": "M.2460", "title": "Key elements for integration of satellite and terrestrial IMT networks", "type": "report"},
    {"id": "M.2478", "title": "Evaluation methodology for IMT-2020 radio interface(s)", "type": "report"},
    # Spectrum related for 6G bands
    {"id": "M.2078", "title": "Spectrum for IMT", "type": "recommendation"},
    {"id": "M.2012", "title": "Detailed specifications of the terrestrial radio interfaces of IMT-Advanced", "type": "recommendation"},
    {"id": "M.2101", "title": "Modelling and simulation of IMT networks and systems for use in sharing and compatibility studies", "type": "recommendation"},
    {"id": "M.2376", "title": "Technical feasibility of IMT in the bands above 6 GHz", "type": "report"},
    {"id": "M.2417", "title": "Technical and operational characteristics of the fixed service in the frequency range 275-1000 GHz", "type": "report"},
]

# ─── O-RAN Alliance 규격 문서 ───────────────────────────────────
ORAN_SPEC_GROUPS = [
    # WG1 - Use Cases and Overall Architecture
    "O-RAN.WG1.OAD",
    "O-RAN.WG1.Use-Cases",
    # WG2 - Non-RT RIC & A1 Interface
    "O-RAN.WG2.Non-RT-RIC-ARCH",
    "O-RAN.WG2.A1AP",
    "O-RAN.WG2.A1TD",
    # WG3 - Near-RT RIC & E2 Interface
    "O-RAN.WG3.E2AP",
    "O-RAN.WG3.E2SM",
    "O-RAN.WG3.RICARCH",
    # WG4 - Open Fronthaul
    "O-RAN.WG4.CUS",
    "O-RAN.WG4.MP",
    # WG5 - Open F1/W1/E1/Xn/X2
    "O-RAN.WG5.C",
    "O-RAN.WG5.LSMA",
    # WG6 - Cloudification and Orchestration
    "O-RAN.WG6.CLDARCH",
    "O-RAN.WG6.O2IMS",
    # WG7 - White-box Hardware
    "O-RAN.WG7.IW",
    # WG10 - OAM
    "O-RAN.WG10.OAM-ARCH",
    # WG11 - Security
    "O-RAN.WG11.Security",
]

# ─── arXiv 검색 키워드 ──────────────────────────────────────────
ARXIV_SEARCH_QUERIES = [
    # 6G 핵심 키워드
    '(cat:cs.NI OR cat:cs.IT OR cat:eess.SP) AND ti:"6G"',
    '(cat:cs.NI OR cat:cs.IT OR cat:eess.SP) AND ti:"sub-THz" OR ti:"sub-terahertz"',
    '(cat:cs.NI OR cat:cs.IT OR cat:eess.SP) AND ti:"ISAC" OR ti:"integrated sensing and communication"',
    '(cat:cs.NI OR cat:cs.IT OR cat:eess.SP) AND ti:"RIS" OR ti:"reconfigurable intelligent surface"',
    '(cat:cs.NI OR cat:cs.IT OR cat:eess.SP) AND ti:"holographic MIMO"',
    '(cat:cs.NI OR cat:cs.IT OR cat:eess.SP) AND ti:"semantic communication"',
    '(cat:cs.NI OR cat:cs.IT OR cat:eess.SP) AND ti:"cell-free massive MIMO"',
    '(cat:cs.NI OR cat:cs.IT OR cat:eess.SP) AND ti:"non-terrestrial network" OR ti:"NTN"',
    '(cat:cs.NI OR cat:cs.IT OR cat:eess.SP) AND ti:"AI native" AND ti:"network"',
    '(cat:cs.NI OR cat:cs.IT OR cat:eess.SP) AND ti:"digital twin" AND ti:"network"',
]

# 2025~2026년 최신 6G 전용 쿼리 (submittedDate 범위로 제한)
ARXIV_6G_LATEST_QUERIES = [
    # 6G 핵심 (~ )
    '(cat:cs.NI OR cat:cs.IT OR cat:eess.SP) AND ti:"6G" AND submittedDate:[202401010000 TO 202612312359]',
    '(cat:cs.NI OR cat:cs.IT OR cat:eess.SP) AND abs:"IMT-2030" AND submittedDate:[202401010000 TO 202612312359]',
    # Sub-THz / 테라헤르츠 통신
    '(cat:cs.NI OR cat:cs.IT OR cat:eess.SP) AND (ti:"terahertz" OR ti:"sub-THz") AND abs:"6G" AND submittedDate:[202401010000 TO 202612312359]',
    # ISAC (통합 센싱/통신)
    '(cat:cs.NI OR cat:cs.IT OR cat:eess.SP) AND ti:"integrated sensing and communication" AND submittedDate:[202401010000 TO 202612312359]',
    # RIS / IRS
    '(cat:cs.NI OR cat:cs.IT OR cat:eess.SP) AND (ti:"reconfigurable intelligent surface" OR ti:"intelligent reflecting surface") AND submittedDate:[202401010000 TO 202612312359]',
    # NTN / 위성-지상 통합
    '(cat:cs.NI OR cat:cs.IT OR cat:eess.SP) AND ti:"non-terrestrial network" AND submittedDate:[202401010000 TO 202612312359]',
    # AI-native 네트워크
    '(cat:cs.NI OR cat:cs.IT OR cat:eess.SP) AND (ti:"AI-native" OR abs:"AI native network") AND submittedDate:[202401010000 TO 202612312359]',
    # Semantic / Goal-oriented
    '(cat:cs.NI OR cat:cs.IT OR cat:eess.SP) AND (ti:"semantic communication" OR ti:"goal-oriented communication") AND submittedDate:[202401010000 TO 202612312359]',
    # Cell-free / distributed MIMO
    '(cat:cs.NI OR cat:cs.IT OR cat:eess.SP) AND ti:"cell-free massive MIMO" AND submittedDate:[202401010000 TO 202612312359]',
    # Holographic MIMO / Near-field
    '(cat:cs.NI OR cat:cs.IT OR cat:eess.SP) AND (ti:"holographic MIMO" OR ti:"near-field communication") AND submittedDate:[202401010000 TO 202612312359]',
    # Digital twin for network
    '(cat:cs.NI OR cat:cs.IT OR cat:eess.SP) AND ti:"digital twin" AND abs:"network" AND submittedDate:[202401010000 TO 202612312359]',
    # LLM/Generative AI for wireless
    '(cat:cs.NI OR cat:cs.IT OR cat:eess.SP) AND (ti:"large language model" OR ti:"generative AI") AND (abs:"wireless" OR abs:"6G") AND submittedDate:[202401010000 TO 202612312359]',
    # 3GPP Rel-19 / 6G study items
    '(cat:cs.NI OR cat:cs.IT OR cat:eess.SP) AND abs:"Release 19" AND submittedDate:[202401010000 TO 202612312359]',
    # Energy-efficient / zero-energy devices
    '(cat:cs.NI OR cat:cs.IT OR cat:eess.SP) AND (ti:"ambient IoT" OR ti:"zero-energy") AND submittedDate:[202401010000 TO 202612312359]',
]

# ─── 뉴스 RSS/Atom 피드 ─────────────────────────────────────────
NEWS_FEEDS = {
    "light_reading": {
        "name": "Light Reading",
        "rss_url": "https://www.lightreading.com/rss.xml",
        "keywords": ["5G", "6G", "Open RAN", "O-RAN", "telecom", "network"],
    },
    "fierce_wireless": {
        "name": "Fierce Wireless",
        "rss_url": "https://www.fiercewireless.com/rss.xml",
        "keywords": ["5G", "6G", "spectrum", "wireless", "telecom"],
    },
    "3gpp_news": {
        "name": "3GPP News",
        "rss_url": "https://www.3gpp.org/news-events/rss",
        "keywords": [],  # 3GPP 뉴스는 전부 수집
    },
    # 3GPP 릴리즈/ITU-R/O-RAN 뉴스 RSS는 URL이 자주 바뀌므로 제거.
    # 3gpp_news (기본 뉴스 RSS)에서 대부분의 릴리즈·이벤트가 포함됨.
    "gsma": {
        "name": "GSMA",
        "rss_url": "https://www.gsma.com/newsroom/feed/",
        "keywords": ["5G", "6G", "spectrum", "network", "mobile"],
    },
}

# ─── 한국 통신 뉴스 RSS / HTML 소스 ───────────────────────────────
# RSS 피드가 있는 소스는 `rss_url`, 없는 소스는 `html_url` + 선택자를 사용.
# 키워드는 한국어/영문 혼용, 2024~2026년 기사 중심.
KOREAN_TELECOM_KEYWORDS = [
    # 사설 5G / 특화망
    "이음5G", "이음 5G", "이음5g", "특화망", "private 5G", "프라이빗 5G",
    # 주파수
    "28GHz", "28㎓", "3.5GHz", "주파수 할당",
    # 국내 통신사
    "KT 5G", "SKT 5G", "SK텔레콤", "LGU+", "LG U+", "LG유플러스", "U+ 5G",
    # 6G
    "6G 연구", "6G", "차세대 통신", "IMT-2030",
    # RAN / 네트워크
    "네트워크 슬라이싱", "슬라이싱", "O-RAN", "오픈랜", "Open RAN",
    # 공공안전 / 재난망
    "PS-LTE", "MCPTT", "재난망", "공공안전", "철도통합망",
    # 일반
    "5G", "통신사", "기지국", "통신망", "통신정책", "RAN",
]

KOREAN_NEWS_FEEDS = {
    # ── RSS 기반 소스 ──────────────────────────────────────
    "etnews_telecom": {
        "name": "전자신문 통신",
        "rss_url": "https://rss.etnews.com/03033.xml",
        "keywords": KOREAN_TELECOM_KEYWORDS,
    },
    "etnews_it": {
        "name": "전자신문 IT",
        "rss_url": "https://rss.etnews.com/03.xml",
        "keywords": KOREAN_TELECOM_KEYWORDS,
    },
    "etnews_latest": {
        "name": "전자신문 속보",
        "rss_url": "https://rss.etnews.com/Section902.xml",
        "keywords": KOREAN_TELECOM_KEYWORDS,
    },
    "zdnet_korea": {
        "name": "ZDNet Korea",
        "rss_url": "https://feeds.feedburner.com/zdkorea",
        "keywords": KOREAN_TELECOM_KEYWORDS,
    },
    # ── HTML 스크랩 기반 소스 (RSS 미제공) ──────────────────
    # best-effort: 사이트 구조 변경 시 _crawl_html_article_list 가 0건 반환
    "ddaily_telecom": {
        "name": "디지털데일리 통신",
        "html_url": "https://www.ddaily.co.kr/page/view_list.php?category=ct002",
        "link_selector": "a.news_list_title, a.title, .tit a, h3 a, h4 a",
        "base_url": "https://www.ddaily.co.kr",
        "keywords": KOREAN_TELECOM_KEYWORDS,
    },
    "msit_press": {
        "name": "과학기술정보통신부 보도자료",
        "html_url": "https://www.msit.go.kr/bbs/list.do?sCode=user&mId=113&mPid=112",
        "link_selector": "a[href*='view.do']",
        "base_url": "https://www.msit.go.kr",
        "keywords": KOREAN_TELECOM_KEYWORDS,
    },
    "kisdi_reports": {
        "name": "KISDI 보고서",
        "html_url": "https://www.kisdi.re.kr/pubs/list.do?bbsSeq=0000000000000000000003",
        "link_selector": "a[href*='view.do'], a.board-title, .title a",
        "base_url": "https://www.kisdi.re.kr",
        "keywords": KOREAN_TELECOM_KEYWORDS,
    },
}

# ─── 벤더 기술 블로그 ────────────────────────────────────────────
VENDOR_BLOG_SOURCES = {
    "ericsson": {
        "name": "Ericsson Technology Review",
        "base_url": "https://www.ericsson.com",
        "blog_url": "https://www.ericsson.com/en/reports-and-papers/ericsson-technology-review",
        "rss_url": "https://www.ericsson.com/en/rss/reports-and-papers",
        "keywords": ["5G", "6G", "O-RAN", "network", "AI", "RAN"],
    },
    "nokia": {
        "name": "Nokia Bell Labs",
        "base_url": "https://www.nokia.com",
        "blog_url": "https://www.nokia.com/bell-labs/research-and-innovation/",
        "rss_url": "https://www.nokia.com/rss/blog/",
        "keywords": ["5G", "6G", "network", "AI", "research"],
    },
    "samsung": {
        "name": "Samsung Research",
        "base_url": "https://research.samsung.com",
        "blog_url": "https://research.samsung.com/blog",
        "rss_url": "",  # Samsung은 RSS 없음 → HTML 파싱
        "keywords": ["6G", "5G", "AI", "network", "communication"],
    },
    "qualcomm": {
        "name": "Qualcomm Tech Blog",
        "base_url": "https://www.qualcomm.com",
        "blog_url": "https://www.qualcomm.com/news/onq",
        "rss_url": "https://www.qualcomm.com/news/onq/feed",
        "keywords": ["5G", "6G", "mmWave", "spectrum", "AI", "modem"],
    },
}


@dataclass
class CrawlResult:
    """크롤링 결과."""

    url: str
    file_path: str
    doc_type: str
    size_bytes: int
    success: bool
    error: str | None = None
    checksum: str = ""


@dataclass
class CrawlManifest:
    """크롤링 매니페스트 - 이전 크롤링 상태 추적."""

    files: dict[str, dict] = field(default_factory=dict)

    def is_new_or_updated(self, key: str, size: int) -> bool:
        if key not in self.files:
            return True
        return self.files[key].get("size") != size

    def mark_downloaded(self, key: str, path: str, size: int, checksum: str) -> None:
        self.files[key] = {
            "path": path,
            "size": size,
            "checksum": checksum,
            "timestamp": time.time(),
        }

    @classmethod
    def load(cls, path: Path) -> CrawlManifest:
        if path.exists():
            data = json.loads(path.read_text())
            return cls(files=data.get("files", {}))
        return cls()

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"files": self.files}, indent=2, ensure_ascii=False))


class DocumentCrawler:
    """통신 기술 문서 크롤러."""

    def __init__(self, output_dir: str = "./data/raw") -> None:
        self._output_dir = Path(output_dir)
        self._output_dir.mkdir(parents=True, exist_ok=True)
        self._manifest_path = self._output_dir / ".crawl_manifest.json"
        self._manifest = CrawlManifest.load(self._manifest_path)
        self._http_client: httpx.AsyncClient | None = None
        self._daily_counter: dict[str, int] = {}
        self._robots_cache: dict[str, urllib.robotparser.RobotFileParser | None] = {}

        # 크롤 에러 전용 파일 핸들러 설정
        log_dir = Path.home() / "Qubi-LLM" / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        error_log_path = log_dir / "crawl_errors.log"
        if not _error_logger.handlers:
            fh = logging.FileHandler(str(error_log_path), encoding="utf-8")
            fh.setLevel(logging.WARNING)
            fh.setFormatter(logging.Formatter(
                "%(asctime)s [%(levelname)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S"
            ))
            _error_logger.addHandler(fh)
            _error_logger.setLevel(logging.WARNING)

    async def _get_http_client(self):
        import httpx
        if self._http_client is None or self._http_client.is_closed:
            self._http_client = httpx.AsyncClient(
                timeout=httpx.Timeout(60.0, connect=30.0),
                follow_redirects=True,
                limits=httpx.Limits(max_connections=10, max_keepalive_connections=5),
                headers={"User-Agent": CHROME_UA},
            )
        return self._http_client

    async def close(self) -> None:
        if self._http_client and not self._http_client.is_closed:
            await self._http_client.aclose()

    # ─── 공용 헬퍼 메서드 ────────────────────────────────────────

    async def _throttle(self) -> None:
        """Random delay between 5-15 seconds to be polite to web servers."""
        delay = random.uniform(5, 15)
        logger.debug("Throttle: sleeping %.1f seconds", delay)
        await asyncio.sleep(delay)

    async def _request_with_backoff(
        self, client, method: str, url: str, max_retries: int = 4, **kwargs
    ):
        """HTTP request with exponential backoff (5s -> 10s -> 20s -> ... max 300s)."""
        delay = 5
        for attempt in range(max_retries + 1):
            try:
                resp = await getattr(client, method)(url, **kwargs)
                resp.raise_for_status()
                return resp
            except Exception as e:
                if attempt == max_retries:
                    raise
                self._log_crawl_error(url, str(e), attempt + 1)
                await asyncio.sleep(min(delay, 300))
                delay *= 2

    async def _check_robots_txt(self, url: str) -> bool:
        """Check robots.txt compliance for the given URL. Returns True if allowed."""
        parsed = urlparse(url)
        domain = f"{parsed.scheme}://{parsed.netloc}"

        if domain not in self._robots_cache:
            robots_url = f"{domain}/robots.txt"
            rp = urllib.robotparser.RobotFileParser()
            rp.set_url(robots_url)
            try:
                client = await self._get_http_client()
                resp = await client.get(robots_url, follow_redirects=True)
                if resp.status_code == 200:
                    rp.parse(resp.text.splitlines())
                else:
                    # If robots.txt not found, allow everything
                    rp.parse([])
            except Exception:
                # On error fetching robots.txt, assume allowed
                rp.parse([])
            self._robots_cache[domain] = rp

        rp = self._robots_cache[domain]
        if rp is None:
            return True
        return rp.can_fetch(CHROME_UA, url)

    def _check_daily_limit(self, source: str, limit: int = 100) -> bool:
        """Check if the daily download limit has been reached for a source."""
        today = time.strftime("%Y-%m-%d")
        key = f"{source}_{today}"
        count = self._daily_counter.get(key, 0)
        if count >= limit:
            logger.warning("Daily limit reached for %s: %d/%d", source, count, limit)
            return False
        self._daily_counter[key] = count + 1
        return True

    def _log_crawl_error(self, url: str, error: str, attempt: int | None = None) -> None:
        """Log a crawl error to the dedicated crawl_errors.log file."""
        if attempt is not None:
            _error_logger.warning(
                "Crawl error (attempt %d) - URL: %s - Error: %s", attempt, url, error
            )
        else:
            _error_logger.warning("Crawl error - URL: %s - Error: %s", url, error)

    # ─── 3GPP FTP Crawling ───────────────────────────────────────

    def crawl_3gpp_ftp(
        self,
        specs: set[str] | None = None,
        releases: list[int] | None = None,
        *,
        incremental: bool = True,
    ) -> list[CrawlResult]:
        """3GPP FTP에서 핵심 규격 PDF를 크롤링.

        Args:
            specs: 수집 대상 스펙 번호 (None이면 CORE_3GPP_SPECS 전체).
            releases: 수집 대상 릴리즈 (None이면 15~18).
            incremental: True면 신규/변경 파일만 다운로드.

        Returns:
            크롤링 결과 목록.
        """
        specs = specs or CORE_3GPP_SPECS
        releases = releases or [15, 16, 17, 18]
        results: list[CrawlResult] = []

        logger.info("3GPP FTP 크롤링 시작: %d specs, releases %s", len(specs), releases)

        try:
            ftp = ftplib.FTP(_3GPP_FTP_HOST, timeout=60)
            ftp.login()  # anonymous
            logger.info("3GPP FTP 연결 성공: %s", _3GPP_FTP_HOST)
        except Exception as e:
            logger.error("3GPP FTP 연결 실패: %s", e)
            return [CrawlResult(
                url=f"ftp://{_3GPP_FTP_HOST}",
                file_path="",
                doc_type="3gpp",
                size_bytes=0,
                success=False,
                error=str(e),
            )]

        try:
            for spec_num in sorted(specs):
                if not self._check_daily_limit("3gpp"):
                    logger.warning("3GPP daily limit reached, stopping")
                    break
                series = spec_num.split(".")[0]
                spec_results = self._crawl_single_spec(
                    ftp, series, spec_num, releases, incremental
                )
                results.extend(spec_results)
        finally:
            try:
                ftp.quit()
            except Exception:
                ftp.close()

        self._manifest.save(self._manifest_path)
        success_count = sum(1 for r in results if r.success)
        logger.info(
            "3GPP FTP 크롤링 완료: %d/%d 성공, %d bytes",
            success_count,
            len(results),
            sum(r.size_bytes for r in results if r.success),
        )
        return results

    def _crawl_single_spec(
        self,
        ftp: ftplib.FTP,
        series: str,
        spec_num: str,
        releases: list[int],
        incremental: bool,
    ) -> list[CrawlResult]:
        """단일 스펙 번호에 대해 FTP에서 최신 PDF를 다운로드."""
        results: list[CrawlResult] = []
        # 3GPP FTP 경로: /Specs/archive/{series}_series/{spec_num}/
        spec_path = f"{_3GPP_SPEC_BASE}/{series}_series/{spec_num}"

        try:
            ftp.cwd(spec_path)
        except ftplib.error_perm:
            logger.debug("스펙 경로 없음: %s", spec_path)
            return results

        # 디렉토리 내 파일 목록 가져오기
        file_list: list[str] = []
        try:
            ftp.retrlines("NLST", file_list.append)
        except ftplib.error_perm:
            return results

        # zip 파일 필터링 (3GPP 규격은 zip으로 배포)
        zip_files = [f for f in file_list if f.lower().endswith(".zip")]

        # Release별 최신 버전만 선택
        for release in releases:
            version_prefix = _RELEASE_VERSION_MAP.get(release, f"{release}.")
            # 파일명 패턴: {spec_num_no_dot}-{version}.zip
            # e.g., 38211-h70.zip (h=17, 70=sub-version)
            matching = self._filter_by_release(zip_files, spec_num, release)
            if not matching:
                continue

            # 최신 버전 선택 (알파벳/숫자 순 마지막)
            latest = sorted(matching)[-1]
            manifest_key = f"3gpp/{spec_num}/{latest}"

            # 파일 크기 확인
            try:
                size = ftp.size(latest) or 0
            except Exception:
                size = 0

            if incremental and not self._manifest.is_new_or_updated(manifest_key, size):
                logger.debug("변경 없음 스킵: %s", latest)
                continue

            # 다운로드
            result = self._download_ftp_file(ftp, latest, spec_num, release, manifest_key)
            results.append(result)

        return results

    def _filter_by_release(
        self, files: list[str], spec_num: str, release: int
    ) -> list[str]:
        """Release 번호에 맞는 파일 필터링.

        3GPP 파일 버전 인코딩:
        - Release 15: version prefix 'f' (f00-f99)
        - Release 16: version prefix 'g' (g00-g99)
        - Release 17: version prefix 'h' (h00-h99)
        - Release 18: version prefix 'i' (i00-i99)
        """
        release_letter_map = {15: "f", 16: "g", 17: "h", 18: "i"}
        letter = release_letter_map.get(release)
        if not letter:
            return []

        spec_clean = spec_num.replace(".", "")
        matched = []
        for f in files:
            fname = f.lower()
            if not fname.startswith(spec_clean.lower()):
                continue
            # 패턴: {spec}-{letter}{digits}.zip
            pattern = rf"^{re.escape(spec_clean)}-?({letter}\d+)\.zip$"
            if re.match(pattern, fname, re.IGNORECASE):
                matched.append(f)
        return matched

    def _download_ftp_file(
        self,
        ftp: ftplib.FTP,
        filename: str,
        spec_num: str,
        release: int,
        manifest_key: str,
    ) -> CrawlResult:
        """FTP 파일 다운로드."""
        dest_dir = self._output_dir / "3gpp" / spec_num
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest_path = dest_dir / filename
        url = f"ftp://{_3GPP_FTP_HOST}{ftp.pwd()}/{filename}"

        try:
            data_chunks: list[bytes] = []
            ftp.retrbinary(f"RETR {filename}", data_chunks.append)
            file_data = b"".join(data_chunks)
            dest_path.write_bytes(file_data)

            checksum = hashlib.sha256(file_data).hexdigest()
            size = len(file_data)

            self._manifest.mark_downloaded(manifest_key, str(dest_path), size, checksum)

            logger.info("다운로드 완료: %s (%d bytes)", filename, size)
            return CrawlResult(
                url=url,
                file_path=str(dest_path),
                doc_type="3gpp",
                size_bytes=size,
                success=True,
                checksum=checksum,
            )
        except Exception as e:
            logger.error("다운로드 실패: %s - %s", filename, e)
            self._log_crawl_error(url, str(e))
            return CrawlResult(
                url=url,
                file_path=str(dest_path),
                doc_type="3gpp",
                size_bytes=0,
                success=False,
                error=str(e),
            )

    # ─── IETF RFC Crawling ───────────────────────────────────────

    async def crawl_ietf_rfcs(
        self,
        rfc_numbers: list[int] | None = None,
        *,
        incremental: bool = True,
    ) -> list[CrawlResult]:
        """IETF RFC 문서를 수집.

        Args:
            rfc_numbers: 수집 대상 RFC 번호 (None이면 CORE_IETF_RFCS 전체).
            incremental: True면 신규/변경 파일만 다운로드.

        Returns:
            크롤링 결과 목록.
        """
        rfc_numbers = rfc_numbers or CORE_IETF_RFCS
        results: list[CrawlResult] = []
        client = await self._get_http_client()

        logger.info("IETF RFC 크롤링 시작: %d RFCs", len(rfc_numbers))

        # 동시 다운로드 (세마포어로 동시성 제한)
        semaphore = asyncio.Semaphore(5)

        async def _download_one(rfc_num: int) -> CrawlResult:
            async with semaphore:
                return await self._download_rfc(client, rfc_num, incremental)

        tasks = [_download_one(n) for n in rfc_numbers]
        results = await asyncio.gather(*tasks)

        self._manifest.save(self._manifest_path)
        success_count = sum(1 for r in results if r.success)
        logger.info("IETF RFC 크롤링 완료: %d/%d 성공", success_count, len(results))
        return list(results)

    async def _download_rfc(
        self,
        client,
        rfc_num: int,
        incremental: bool,
    ) -> CrawlResult:
        """단일 RFC 다운로드 (텍스트 형식). 여러 소스를 순서대로 시도."""
        manifest_key = f"ietf/rfc{rfc_num}"

        dest_dir = self._output_dir / "ietf"
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest_path = dest_dir / f"rfc{rfc_num}.txt"

        # Primary URL for result reporting
        primary_url = f"https://www.ietf.org/rfc/rfc{rfc_num}.txt"

        # 이미 다운로드했으면 스킵
        if incremental and manifest_key in self._manifest.files and dest_path.exists():
            logger.debug("RFC %d 이미 수집됨, 스킵", rfc_num)
            return CrawlResult(
                url=primary_url,
                file_path=str(dest_path),
                doc_type="ietf_rfc",
                size_bytes=self._manifest.files[manifest_key].get("size", 0),
                success=True,
                checksum=self._manifest.files[manifest_key].get("checksum", ""),
            )

        if not self._check_daily_limit("ietf"):
            return CrawlResult(
                url=primary_url, file_path=str(dest_path), doc_type="ietf_rfc",
                size_bytes=0, success=False, error="Daily limit reached for ietf",
            )

        # Try multiple sources in order
        urls_to_try = [
            f"https://www.ietf.org/rfc/rfc{rfc_num}.txt",
            f"https://datatracker.ietf.org/doc/rfc{rfc_num}/",
            f"https://www.rfc-editor.org/rfc/rfc{rfc_num}.txt",
        ]

        for try_url in urls_to_try:
            # robots.txt check
            if not await self._check_robots_txt(try_url):
                logger.debug("RFC %d blocked by robots.txt: %s", rfc_num, try_url)
                continue

            await self._throttle()

            try:
                resp = await self._request_with_backoff(client, "get", try_url)
                data = resp.content

                # datatracker returns HTML; try to extract txt link from it
                if "datatracker.ietf.org" in try_url and b"<!DOCTYPE" in data[:200]:
                    # Extract the plain text link from the datatracker page
                    html_text = data.decode("utf-8", errors="replace")
                    txt_match = re.search(
                        r'href="([^"]*rfc' + str(rfc_num) + r'\.txt[^"]*)"',
                        html_text, re.IGNORECASE,
                    )
                    if txt_match:
                        txt_url = urljoin(try_url, txt_match.group(1))
                        resp2 = await self._request_with_backoff(client, "get", txt_url)
                        data = resp2.content
                    else:
                        continue

                if len(data) < 100:
                    continue

                dest_path.write_bytes(data)
                checksum = hashlib.sha256(data).hexdigest()
                size = len(data)
                self._manifest.mark_downloaded(manifest_key, str(dest_path), size, checksum)

                logger.info("RFC %d 다운로드 완료 (%d bytes) from %s", rfc_num, size, try_url)
                return CrawlResult(
                    url=try_url,
                    file_path=str(dest_path),
                    doc_type="ietf_rfc",
                    size_bytes=size,
                    success=True,
                    checksum=checksum,
                )
            except Exception as e:
                self._log_crawl_error(try_url, str(e))
                continue

        error_msg = f"RFC {rfc_num} download failed from all sources"
        logger.error(error_msg)
        self._log_crawl_error(primary_url, error_msg)
        return CrawlResult(
            url=primary_url,
            file_path=str(dest_path),
            doc_type="ietf_rfc",
            size_bytes=0,
            success=False,
            error=error_msg,
        )

    # ─── 범용 메서드 ─────────────────────────────────────────────

    async def crawl_directory(self, path: str) -> list[CrawlResult]:
        """로컬 디렉토리에서 문서를 수집."""
        results: list[CrawlResult] = []
        dir_path = Path(path)
        if not dir_path.is_dir():
            return results

        for file_path in dir_path.rglob("*"):
            if file_path.is_file() and file_path.suffix.lower() in {
                ".pdf", ".doc", ".docx", ".txt", ".html", ".zip"
            }:
                size = file_path.stat().st_size
                checksum = hashlib.sha256(file_path.read_bytes()).hexdigest()
                doc_type = "3gpp" if "3gpp" in str(file_path).lower() else "general"
                results.append(CrawlResult(
                    url=f"file://{file_path}",
                    file_path=str(file_path),
                    doc_type=doc_type,
                    size_bytes=size,
                    success=True,
                    checksum=checksum,
                ))

        return results

    async def crawl_url(self, url: str) -> CrawlResult:
        """URL에서 문서를 다운로드."""
        client = await self._get_http_client()
        filename = url.split("/")[-1] or "download"
        dest_path = self._output_dir / "downloads" / filename
        dest_path.parent.mkdir(parents=True, exist_ok=True)

        try:
            resp = await client.get(url)
            resp.raise_for_status()
            data = resp.content
            dest_path.write_bytes(data)
            checksum = hashlib.sha256(data).hexdigest()
            return CrawlResult(
                url=url,
                file_path=str(dest_path),
                doc_type="url",
                size_bytes=len(data),
                success=True,
                checksum=checksum,
            )
        except Exception as e:
            return CrawlResult(
                url=url,
                file_path=str(dest_path),
                doc_type="url",
                size_bytes=0,
                success=False,
                error=str(e),
            )

    # ─── ITU-R IMT-2030 (6G) Crawling ──────────────────────────────

    async def crawl_itu_r(
        self,
        documents: list[dict] | None = None,
        *,
        incremental: bool = True,
    ) -> list[CrawlResult]:
        """ITU-R IMT-2030 관련 권고안 및 보고서 수집.

        ITU 공개 문서 포털에서 PDF를 다운로드한다.

        Args:
            documents: 수집 대상 문서 목록 (None이면 ITU_R_DOCUMENTS 전체).
            incremental: True면 신규/변경 파일만 다운로드.
        """
        documents = documents or ITU_R_DOCUMENTS
        results: list[CrawlResult] = []
        client = await self._get_http_client()

        logger.info("ITU-R 크롤링 시작: %d 문서", len(documents))

        dest_dir = self._output_dir / "itu-r"
        dest_dir.mkdir(parents=True, exist_ok=True)

        semaphore = asyncio.Semaphore(3)

        async def _download_one(doc_info: dict) -> CrawlResult:
            async with semaphore:
                return await self._download_itu_doc(client, doc_info, dest_dir, incremental)

        tasks = [_download_one(d) for d in documents]
        results = await asyncio.gather(*tasks)

        self._manifest.save(self._manifest_path)
        success_count = sum(1 for r in results if r.success)
        logger.info("ITU-R 크롤링 완료: %d/%d 성공", success_count, len(results))
        return list(results)

    async def _download_itu_doc(
        self,
        client,
        doc_info: dict,
        dest_dir: Path,
        incremental: bool,
    ) -> CrawlResult:
        """단일 ITU-R 문서 다운로드."""
        doc_id = doc_info["id"]
        doc_type_suffix = doc_info.get("type", "recommendation")
        manifest_key = f"itu-r/{doc_id}"

        # ITU-R 문서 URL 패턴 (공개 접근 가능한 경로)
        # 권고안: R-REC-{id}
        # 보고서: R-REP-{id}
        if doc_type_suffix == "recommendation":
            url = f"https://www.itu.int/dms_pubrec/itu-r/rec/m/R-REC-{doc_id}-0-202311-I!!PDF-E.pdf"
        else:
            url = f"https://www.itu.int/dms_pub/itu-r/opb/rep/R-REP-{doc_id}-2023-PDF-E.pdf"

        filename = f"ITU-R_{doc_id}.pdf"
        dest_path = dest_dir / filename

        if incremental and manifest_key in self._manifest.files and dest_path.exists():
            logger.debug("ITU-R %s 이미 수집됨, 스킵", doc_id)
            return CrawlResult(
                url=url, file_path=str(dest_path), doc_type="itu_r",
                size_bytes=self._manifest.files[manifest_key].get("size", 0),
                success=True,
                checksum=self._manifest.files[manifest_key].get("checksum", ""),
            )

        if not self._check_daily_limit("itu_r"):
            return CrawlResult(
                url=url, file_path=str(dest_path), doc_type="itu_r",
                size_bytes=0, success=False, error="Daily limit reached for itu_r",
            )

        # 여러 URL 패턴 시도 (ITU 문서 URL이 변동될 수 있음, 최신 연도부터)
        url_patterns = [
            # 2025~2026년 최신 리비전 (IMT-2030 관련 문서 우선)
            f"https://www.itu.int/dms_pubrec/itu-r/rec/m/R-REC-{doc_id}-0-202511-I!!PDF-E.pdf",
            f"https://www.itu.int/dms_pubrec/itu-r/rec/m/R-REC-{doc_id}-1-202511-I!!PDF-E.pdf",
            f"https://www.itu.int/dms_pubrec/itu-r/rec/m/R-REC-{doc_id}-0-202505-I!!PDF-E.pdf",
            f"https://www.itu.int/dms_pub/itu-r/opb/rep/R-REP-{doc_id}-2025-PDF-E.pdf",
            f"https://www.itu.int/dms_pub/itu-r/opb/rep/R-REP-{doc_id}-2026-PDF-E.pdf",
            # 2024
            f"https://www.itu.int/dms_pub/itu-r/opb/rep/R-REP-{doc_id}-2024-PDF-E.pdf",
            f"https://www.itu.int/dms_pubrec/itu-r/rec/m/R-REC-{doc_id}-0-202411-I!!PDF-E.pdf",
            # 2023 fallback
            url,
            f"https://www.itu.int/dms_pubrec/itu-r/rec/m/R-REC-{doc_id}-0-202306-I!!PDF-E.pdf",
            f"https://www.itu.int/dms_pubrec/itu-r/rec/m/R-REC-{doc_id}-1-202311-I!!PDF-E.pdf",
        ]

        for try_url in url_patterns:
            if not await self._check_robots_txt(try_url):
                logger.debug("ITU-R %s blocked by robots.txt: %s", doc_id, try_url)
                continue

            await self._throttle()

            try:
                resp = await self._request_with_backoff(
                    client, "get", try_url, follow_redirects=True
                )
                if len(resp.content) > 1000:
                    data = resp.content
                    dest_path.write_bytes(data)
                    checksum = hashlib.sha256(data).hexdigest()
                    self._manifest.mark_downloaded(manifest_key, str(dest_path), len(data), checksum)
                    logger.info("ITU-R %s 다운로드 완료 (%d bytes)", doc_id, len(data))
                    return CrawlResult(
                        url=try_url, file_path=str(dest_path), doc_type="itu_r",
                        size_bytes=len(data), success=True, checksum=checksum,
                    )
            except Exception as e:
                self._log_crawl_error(try_url, str(e))
                continue

        # HTML 페이지에서 PDF 링크를 찾는 폴백
        try:
            search_url = f"https://www.itu.int/rec/R-REC-{doc_id}/en"
            if await self._check_robots_txt(search_url):
                await self._throttle()
                resp = await self._request_with_backoff(
                    client, "get", search_url, follow_redirects=True
                )
                # PDF 링크 추출
                pdf_links = re.findall(r'href="([^"]*\.pdf)"', resp.text, re.IGNORECASE)
                for pdf_link in pdf_links:
                    if "PDF-E" in pdf_link or doc_id.replace(".", "") in pdf_link:
                        full_url = urljoin(search_url, pdf_link)
                        await self._throttle()
                        resp2 = await self._request_with_backoff(
                            client, "get", full_url, follow_redirects=True
                        )
                        if len(resp2.content) > 1000:
                            data = resp2.content
                            dest_path.write_bytes(data)
                            checksum = hashlib.sha256(data).hexdigest()
                            self._manifest.mark_downloaded(manifest_key, str(dest_path), len(data), checksum)
                            logger.info("ITU-R %s 다운로드 완료 (폴백, %d bytes)", doc_id, len(data))
                            return CrawlResult(
                                url=full_url, file_path=str(dest_path), doc_type="itu_r",
                                size_bytes=len(data), success=True, checksum=checksum,
                            )
        except Exception as e:
            self._log_crawl_error(f"ITU-R fallback {doc_id}", str(e))

        logger.warning("ITU-R %s 다운로드 실패 (모든 URL 패턴 실패)", doc_id)
        self._log_crawl_error(url, f"All URL patterns failed for {doc_id}")
        return CrawlResult(
            url=url, file_path=str(dest_path), doc_type="itu_r",
            size_bytes=0, success=False, error=f"All URL patterns failed for {doc_id}",
        )

    # ─── O-RAN Alliance Crawling ────────────────────────────────────

    async def crawl_oran(
        self,
        spec_groups: list[str] | None = None,
        *,
        incremental: bool = True,
    ) -> list[CrawlResult]:
        """O-RAN Alliance 규격 문서 수집.

        O-RAN Alliance 공개 규격 PDF를 다운로드한다.
        O-RAN 규격은 일부만 공개 접근 가능하며, 공개된 규격과 백서를 수집한다.

        Args:
            spec_groups: 수집 대상 WG 스펙 그룹 (None이면 ORAN_SPEC_GROUPS 전체).
            incremental: True면 신규/변경 파일만 다운로드.
        """
        spec_groups = spec_groups or ORAN_SPEC_GROUPS
        results: list[CrawlResult] = []
        client = await self._get_http_client()

        logger.info("O-RAN 크롤링 시작: %d spec groups", len(spec_groups))

        dest_dir = self._output_dir / "oran"
        dest_dir.mkdir(parents=True, exist_ok=True)

        # 1. O-RAN 공개 스펙 페이지에서 PDF 링크 수집
        oran_pages = [
            "https://specifications.o-ran.org/specifications",
            "https://www.o-ran.org/specifications",
            "https://orandownloadsweb.azurewebsites.net/specifications",
        ]

        pdf_urls: list[dict] = []

        for page_url in oran_pages:
            if not await self._check_robots_txt(page_url):
                logger.debug("O-RAN page blocked by robots.txt: %s", page_url)
                continue

            await self._throttle()

            try:
                resp = await self._request_with_backoff(
                    client, "get", page_url, follow_redirects=True
                )

                # HTML에서 PDF 링크 추출
                links = re.findall(r'href="([^"]*\.pdf[^"]*)"', resp.text, re.IGNORECASE)
                for link in links:
                    full_url = urljoin(page_url, link)
                    filename = urlparse(full_url).path.split("/")[-1]
                    # 타겟 WG 스펙과 매칭
                    for sg in spec_groups:
                        sg_clean = sg.replace(".", "").replace("-", "").lower()
                        if sg_clean in filename.replace(".", "").replace("-", "").lower():
                            pdf_urls.append({
                                "url": full_url,
                                "filename": filename,
                                "spec_group": sg,
                            })
                            break
                break  # 첫 성공 페이지에서 중단
            except Exception as e:
                logger.debug("O-RAN 페이지 접근 실패: %s - %s", page_url, e)
                self._log_crawl_error(page_url, str(e))
                continue

        # 2. O-RAN 공개 백서 수집
        whitepaper_urls = [
            {
                "url": "https://www.o-ran.org/s/O-RAN-Architecture-Description-v10.pdf",
                "filename": "O-RAN-Architecture-Description-v10.pdf",
                "spec_group": "O-RAN.WG1.OAD",
            },
            {
                "url": "https://www.o-ran.org/s/O-RAN-Use-Cases-and-Deployment-Scenarios.pdf",
                "filename": "O-RAN-Use-Cases-and-Deployment-Scenarios.pdf",
                "spec_group": "O-RAN.WG1.Use-Cases",
            },
        ]
        pdf_urls.extend(whitepaper_urls)

        # 3. 다운로드
        semaphore = asyncio.Semaphore(3)

        async def _download_oran(info: dict) -> CrawlResult:
            async with semaphore:
                if not self._check_daily_limit("oran"):
                    return CrawlResult(
                        url=info["url"], file_path="", doc_type="oran",
                        size_bytes=0, success=False, error="Daily limit reached for oran",
                    )
                return await self._download_generic_pdf(
                    client, info["url"], info["filename"],
                    dest_dir, "oran", f"oran/{info['filename']}",
                    incremental,
                )

        if pdf_urls:
            tasks = [_download_oran(info) for info in pdf_urls]
            results = await asyncio.gather(*tasks)
        else:
            logger.warning("O-RAN 공개 PDF를 찾지 못함. 백서만 시도합니다.")
            tasks = [_download_oran(info) for info in whitepaper_urls]
            results = await asyncio.gather(*tasks)

        self._manifest.save(self._manifest_path)
        success_count = sum(1 for r in results if r.success)
        logger.info("O-RAN 크롤링 완료: %d/%d 성공", success_count, len(results))
        return list(results)

    # ─── arXiv 6G 논문 Crawling ─────────────────────────────────────

    async def crawl_arxiv(
        self,
        queries: list[str] | None = None,
        max_results_per_query: int = 50,
        *,
        incremental: bool = True,
    ) -> list[CrawlResult]:
        """arXiv에서 6G 관련 연구 논문 PDF를 수집.

        arXiv API를 사용하여 cs.NI, cs.IT, eess.SP 카테고리에서
        6G, Sub-THz, ISAC, RIS, holographic MIMO 키워드 논문을 다운로드한다.

        Args:
            queries: arXiv 검색 쿼리 (None이면 ARXIV_SEARCH_QUERIES).
            max_results_per_query: 쿼리당 최대 결과 수.
            incremental: True면 신규/변경 논문만 다운로드.
        """
        queries = queries or ARXIV_SEARCH_QUERIES
        results: list[CrawlResult] = []
        client = await self._get_http_client()

        logger.info("arXiv 크롤링 시작: %d 쿼리, 쿼리당 최대 %d", len(queries), max_results_per_query)

        dest_dir = self._output_dir / "arxiv"
        dest_dir.mkdir(parents=True, exist_ok=True)

        # arXiv API로 논문 메타데이터 수집
        all_papers: list[dict] = []
        seen_ids: set[str] = set()

        for query in queries:
            try:
                papers = await self._search_arxiv(client, query, max_results_per_query)
                for paper in papers:
                    if paper["arxiv_id"] not in seen_ids:
                        seen_ids.add(paper["arxiv_id"])
                        all_papers.append(paper)
            except Exception as e:
                logger.error("arXiv 검색 실패: %s - %s", query[:50], e)
                self._log_crawl_error(f"arxiv-search:{query[:50]}", str(e))
            # arXiv API rate limit: 공식 권장 3초지만 실측 429 빈발 → 10초로 확대
            await asyncio.sleep(10)

        logger.info("arXiv 고유 논문 %d편 발견", len(all_papers))

        # PDF 다운로드 — arXiv 공식 권장 3s 간격, 동시성 1 로 보수적 처리
        semaphore = asyncio.Semaphore(1)

        async def _download_paper(paper: dict) -> CrawlResult:
            async with semaphore:
                result = await self._download_arxiv_pdf(
                    client, paper, dest_dir, incremental
                )
                await asyncio.sleep(3)  # arXiv rate-limit 준수
                return result

        tasks = [_download_paper(p) for p in all_papers]
        results = await asyncio.gather(*tasks)

        self._manifest.save(self._manifest_path)
        success_count = sum(1 for r in results if r.success)
        logger.info("arXiv 크롤링 완료: %d/%d 성공", success_count, len(results))
        return list(results)

    async def _search_arxiv(
        self, client, query: str, max_results: int
    ) -> list[dict]:
        """arXiv API로 논문 검색 — 429 발생 시 지수 백오프 재시도."""
        import urllib.parse

        # HTTPS to avoid 301 redirect that causes "Event loop is closed" bug
        base_url = "https://export.arxiv.org/api/query"
        params = {
            "search_query": query,
            "start": 0,
            "max_results": max_results,
            "sortBy": "submittedDate",
            "sortOrder": "descending",
        }
        url = f"{base_url}?{urllib.parse.urlencode(params)}"

        # arXiv API 는 공격적인 throttling — 429 시 30s / 60s / 120s 백오프
        backoffs = [30, 60, 120]
        last_exc: Exception | None = None
        for attempt, backoff in enumerate([0] + backoffs):
            if backoff:
                logger.warning("arXiv 429 backoff %ds (attempt %d)", backoff, attempt)
                await asyncio.sleep(backoff)
            try:
                resp = await client.get(url)
                if resp.status_code == 429:
                    last_exc = RuntimeError("arXiv 429 rate-limited")
                    continue
                resp.raise_for_status()
                break
            except Exception as e:
                last_exc = e
                # 비-429 에러는 즉시 실패 (재시도 의미 없음)
                if "429" not in str(e):
                    raise
        else:
            raise last_exc or RuntimeError("arXiv search failed")

        # Atom XML 파싱
        root = ET.fromstring(resp.text)
        ns = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}

        papers = []
        for entry in root.findall("atom:entry", ns):
            title_el = entry.find("atom:title", ns)
            summary_el = entry.find("atom:summary", ns)
            id_el = entry.find("atom:id", ns)
            published_el = entry.find("atom:published", ns)

            if id_el is None:
                continue

            arxiv_url = id_el.text.strip()
            arxiv_id = arxiv_url.split("/abs/")[-1] if "/abs/" in arxiv_url else arxiv_url.split("/")[-1]

            # PDF URL 추출
            pdf_url = ""
            for link in entry.findall("atom:link", ns):
                if link.get("title") == "pdf":
                    pdf_url = link.get("href", "")
                    break
            if not pdf_url:
                pdf_url = f"https://arxiv.org/pdf/{arxiv_id}.pdf"

            # 카테고리
            categories = []
            for cat in entry.findall("atom:category", ns):
                term = cat.get("term", "")
                if term:
                    categories.append(term)

            # 저자
            authors = []
            for author in entry.findall("atom:author", ns):
                name_el = author.find("atom:name", ns)
                if name_el is not None and name_el.text:
                    authors.append(name_el.text.strip())

            papers.append({
                "arxiv_id": arxiv_id,
                "title": title_el.text.strip() if title_el is not None and title_el.text else "",
                "summary": summary_el.text.strip() if summary_el is not None and summary_el.text else "",
                "pdf_url": pdf_url,
                "published": published_el.text.strip() if published_el is not None and published_el.text else "",
                "categories": categories,
                "authors": authors[:5],  # 최대 5명
            })

        return papers

    async def _download_arxiv_pdf(
        self, client, paper: dict, dest_dir: Path, incremental: bool
    ) -> CrawlResult:
        """arXiv 논문 PDF 다운로드."""
        arxiv_id = paper["arxiv_id"]
        safe_id = arxiv_id.replace("/", "_").replace(".", "_")
        manifest_key = f"arxiv/{arxiv_id}"
        filename = f"arxiv_{safe_id}.pdf"
        dest_path = dest_dir / filename
        url = paper["pdf_url"]

        if incremental and manifest_key in self._manifest.files and dest_path.exists():
            return CrawlResult(
                url=url, file_path=str(dest_path), doc_type="arxiv",
                size_bytes=self._manifest.files[manifest_key].get("size", 0),
                success=True,
                checksum=self._manifest.files[manifest_key].get("checksum", ""),
            )

        if not self._check_daily_limit("arxiv"):
            return CrawlResult(
                url=url, file_path=str(dest_path), doc_type="arxiv",
                size_bytes=0, success=False, error="Daily limit reached for arxiv",
            )

        try:
            # Use backoff for PDF downloads (not for API search)
            await self._throttle()
            resp = await self._request_with_backoff(
                client, "get", url, follow_redirects=True
            )
            data = resp.content

            if len(data) < 1000:
                return CrawlResult(
                    url=url, file_path=str(dest_path), doc_type="arxiv",
                    size_bytes=0, success=False, error="Downloaded file too small",
                )

            dest_path.write_bytes(data)
            checksum = hashlib.sha256(data).hexdigest()
            self._manifest.mark_downloaded(manifest_key, str(dest_path), len(data), checksum)

            # 메타데이터 사이드카 파일 저장
            meta_path = dest_path.with_suffix(".meta.json")
            meta_path.write_text(json.dumps({
                "arxiv_id": arxiv_id,
                "title": paper["title"],
                "authors": paper["authors"],
                "categories": paper["categories"],
                "published": paper["published"],
                "summary": paper["summary"][:500],
            }, ensure_ascii=False, indent=2))

            logger.info("arXiv %s 다운로드 완료 (%d bytes)", arxiv_id, len(data))
            return CrawlResult(
                url=url, file_path=str(dest_path), doc_type="arxiv",
                size_bytes=len(data), success=True, checksum=checksum,
            )
        except Exception as e:
            logger.error("arXiv %s 다운로드 실패: %s", arxiv_id, e)
            self._log_crawl_error(url, str(e))
            return CrawlResult(
                url=url, file_path=str(dest_path), doc_type="arxiv",
                size_bytes=0, success=False, error=str(e),
            )

    # ─── 뉴스/이슈 Crawling ─────────────────────────────────────────

    async def crawl_news(
        self,
        feeds: dict | None = None,
        max_articles_per_feed: int = 50,
        *,
        incremental: bool = True,
    ) -> list[CrawlResult]:
        """통신 뉴스 사이트 RSS 피드에서 기사를 수집.

        Light Reading, Fierce Wireless, 3GPP News, GSMA 뉴스를 크롤링한다.

        Args:
            feeds: RSS 피드 설정 (None이면 NEWS_FEEDS).
            max_articles_per_feed: 피드당 최대 기사 수.
            incremental: True면 신규 기사만 수집.
        """
        feeds = feeds or NEWS_FEEDS
        results: list[CrawlResult] = []
        client = await self._get_http_client()

        logger.info("뉴스 크롤링 시작: %d 피드", len(feeds))

        dest_dir = self._output_dir / "news"
        dest_dir.mkdir(parents=True, exist_ok=True)

        for feed_key, feed_config in feeds.items():
            try:
                feed_results = await self._crawl_rss_feed(
                    client, feed_key, feed_config, dest_dir,
                    max_articles_per_feed, incremental,
                )
                results.extend(feed_results)
            except Exception as e:
                logger.error("뉴스 피드 크롤링 실패: %s - %s", feed_config["name"], e)
                self._log_crawl_error(feed_config["rss_url"], str(e))
                results.append(CrawlResult(
                    url=feed_config["rss_url"], file_path="", doc_type="news",
                    size_bytes=0, success=False, error=str(e),
                ))

        self._manifest.save(self._manifest_path)
        success_count = sum(1 for r in results if r.success)
        logger.info("뉴스 크롤링 완료: %d/%d 성공", success_count, len(results))
        return results

    async def _crawl_rss_feed(
        self, client, feed_key: str, feed_config: dict,
        dest_dir: Path, max_articles: int, incremental: bool,
    ) -> list[CrawlResult]:
        """단일 RSS 피드 크롤링."""
        results: list[CrawlResult] = []
        rss_url = feed_config["rss_url"]
        keywords = feed_config.get("keywords", [])

        if not await self._check_robots_txt(rss_url):
            logger.debug("RSS feed blocked by robots.txt: %s", rss_url)
            return results

        await self._throttle()

        try:
            resp = await self._request_with_backoff(
                client, "get", rss_url, follow_redirects=True
            )
        except Exception as e:
            logger.warning("RSS 피드 접근 실패: %s - %s", rss_url, e)
            self._log_crawl_error(rss_url, str(e))
            return results

        # RSS/Atom XML 파싱
        try:
            root = ET.fromstring(resp.text)
        except ET.ParseError:
            logger.warning("RSS XML 파싱 실패: %s", rss_url)
            return results

        articles: list[dict] = []

        # RSS 2.0 형식
        for item in root.findall(".//item"):
            title = item.findtext("title", "").strip()
            link = item.findtext("link", "").strip()
            description = item.findtext("description", "").strip()
            pub_date = item.findtext("pubDate", "").strip()

            if not link:
                continue

            # 키워드 필터링
            if keywords:
                text = f"{title} {description}".lower()
                if not any(kw.lower() in text for kw in keywords):
                    continue

            articles.append({
                "title": title,
                "link": link,
                "description": description,
                "pub_date": pub_date,
            })

        # Atom 형식 폴백
        if not articles:
            ns = {"atom": "http://www.w3.org/2005/Atom"}
            for entry in root.findall(".//atom:entry", ns) or root.findall(".//entry"):
                title_el = entry.find("atom:title", ns) or entry.find("title")
                link_el = entry.find("atom:link[@rel='alternate']", ns) or entry.find("atom:link", ns) or entry.find("link")
                summary_el = entry.find("atom:summary", ns) or entry.find("summary")
                published_el = entry.find("atom:published", ns) or entry.find("published")

                title = title_el.text.strip() if title_el is not None and title_el.text else ""
                link = link_el.get("href", "") if link_el is not None else ""
                description = summary_el.text.strip() if summary_el is not None and summary_el.text else ""
                pub_date = published_el.text.strip() if published_el is not None and published_el.text else ""

                if not link:
                    continue

                if keywords:
                    text = f"{title} {description}".lower()
                    if not any(kw.lower() in text for kw in keywords):
                        continue

                articles.append({
                    "title": title, "link": link,
                    "description": description, "pub_date": pub_date,
                })

        # 최대 기사 수 제한
        articles = articles[:max_articles]

        # 기사 본문 다운로드 (HTML → 텍스트)
        feed_dir = dest_dir / feed_key
        feed_dir.mkdir(parents=True, exist_ok=True)

        semaphore = asyncio.Semaphore(3)

        async def _download_article(article: dict) -> CrawlResult:
            async with semaphore:
                return await self._download_news_article(
                    client, feed_key, article, feed_dir, incremental,
                )

        if articles:
            tasks = [_download_article(a) for a in articles]
            results = await asyncio.gather(*tasks)

        return list(results)

    async def _download_news_article(
        self, client, feed_key: str, article: dict,
        dest_dir: Path, incremental: bool,
    ) -> CrawlResult:
        """뉴스 기사 HTML을 텍스트로 다운로드."""
        url = article["link"]
        url_hash = hashlib.md5(url.encode()).hexdigest()[:12]
        manifest_key = f"news/{feed_key}/{url_hash}"
        filename = f"{url_hash}.txt"
        dest_path = dest_dir / filename

        if incremental and manifest_key in self._manifest.files and dest_path.exists():
            return CrawlResult(
                url=url, file_path=str(dest_path), doc_type="news",
                size_bytes=self._manifest.files[manifest_key].get("size", 0),
                success=True,
                checksum=self._manifest.files[manifest_key].get("checksum", ""),
            )

        if not self._check_daily_limit("news"):
            return CrawlResult(
                url=url, file_path=str(dest_path), doc_type="news",
                size_bytes=0, success=False, error="Daily limit reached for news",
            )

        if not await self._check_robots_txt(url):
            logger.debug("News article blocked by robots.txt: %s", url)
            return CrawlResult(
                url=url, file_path=str(dest_path), doc_type="news",
                size_bytes=0, success=False, error="Blocked by robots.txt",
            )

        await self._throttle()

        try:
            resp = await self._request_with_backoff(
                client, "get", url, follow_redirects=True
            )
            html = resp.text

            # HTML에서 텍스트 추출 (간이 방법)
            text = self._html_to_text(html)

            # 메타데이터 헤더 추가
            content = (
                f"Title: {article['title']}\n"
                f"Source: {url}\n"
                f"Date: {article.get('pub_date', '')}\n"
                f"---\n\n"
                f"{text}"
            )

            data = content.encode("utf-8")
            dest_path.write_bytes(data)
            checksum = hashlib.sha256(data).hexdigest()
            self._manifest.mark_downloaded(manifest_key, str(dest_path), len(data), checksum)

            logger.debug("뉴스 기사 수집: %s", article["title"][:60])
            return CrawlResult(
                url=url, file_path=str(dest_path), doc_type="news",
                size_bytes=len(data), success=True, checksum=checksum,
            )
        except Exception as e:
            self._log_crawl_error(url, str(e))
            return CrawlResult(
                url=url, file_path=str(dest_path), doc_type="news",
                size_bytes=0, success=False, error=str(e),
            )

    # ─── 한국 통신 뉴스 크롤링 ──────────────────────────────────────
    async def crawl_korean_news(
        self,
        feeds: dict | None = None,
        max_articles_per_feed: int = 50,
        *,
        incremental: bool = True,
    ) -> list[CrawlResult]:
        """한국 통신 관련 뉴스·보도자료 수집.

        전자신문·ZDNet Korea는 RSS, 디지털데일리·MSIT·KISDI 는 HTML 스크랩.
        수집된 기사는 `data/raw/news/korean/<feed_key>/<hash>.txt` 로 저장,
        파이프라인이 이를 파싱/청킹/임베딩.

        Args:
            feeds: 기본 KOREAN_NEWS_FEEDS 대신 사용할 설정.
            max_articles_per_feed: 한 피드 당 최대 수집 기사.
            incremental: True면 manifest에 이미 있는 URL 스킵.
        """
        feeds = feeds or KOREAN_NEWS_FEEDS
        results: list[CrawlResult] = []
        client = await self._get_http_client()

        # 403 회피: 이 세션 동안 기본 UA 교체 (세션 전체 일관성 유지)
        picked_ua = _pick_ua()
        try:
            client.headers["User-Agent"] = picked_ua
            logger.info("한국 뉴스 세션 UA: %s...", picked_ua[:50])
        except Exception:
            pass

        logger.info("한국 통신 뉴스 크롤링 시작: %d 소스", len(feeds))
        dest_dir = self._output_dir / "news" / "korean"
        dest_dir.mkdir(parents=True, exist_ok=True)

        for feed_key, feed_config in feeds.items():
            try:
                if feed_config.get("rss_url"):
                    feed_results = await self._crawl_rss_feed(
                        client, feed_key, feed_config, dest_dir,
                        max_articles_per_feed, incremental,
                    )
                elif feed_config.get("html_url"):
                    feed_results = await self._crawl_html_article_list(
                        client, feed_key, feed_config, dest_dir,
                        max_articles_per_feed, incremental,
                    )
                else:
                    logger.warning("소스 설정에 rss_url / html_url 없음: %s", feed_key)
                    continue
                results.extend(feed_results)
            except Exception as e:
                logger.error("한국 뉴스 크롤링 실패: %s - %s",
                             feed_config.get("name", feed_key), e)
                url = feed_config.get("rss_url") or feed_config.get("html_url", "")
                self._log_crawl_error(url, str(e))
                results.append(CrawlResult(
                    url=url, file_path="", doc_type="korean_news",
                    size_bytes=0, success=False, error=str(e),
                ))

        self._manifest.save(self._manifest_path)
        success = sum(1 for r in results if r.success)
        logger.info("한국 뉴스 크롤링 완료: %d/%d 성공", success, len(results))
        return results

    async def _crawl_html_article_list(
        self,
        client,
        feed_key: str,
        feed_config: dict,
        dest_dir: Path,
        max_articles: int,
        incremental: bool,
    ) -> list[CrawlResult]:
        """RSS 없는 한국 기관/언론 사이트의 리스트 페이지에서 기사 링크 추출 → 본문 수집.

        link_selector 는 리스트 페이지의 기사 링크에 해당하는 CSS 선택자 (ddaily/msit/kisdi).
        정규식 기반 파싱으로 BS4 의존 회피.
        """
        results: list[CrawlResult] = []
        url = feed_config["html_url"]
        base_url = feed_config.get("base_url", "")
        keywords = feed_config.get("keywords", [])

        if not await self._check_robots_txt(url):
            logger.info("HTML list blocked by robots.txt: %s", url)
            return results

        await self._throttle()

        try:
            resp = await self._request_with_backoff(
                client, "get", url, follow_redirects=True,
            )
        except Exception as e:
            logger.warning("HTML list fetch 실패: %s - %s", url, e)
            self._log_crawl_error(url, str(e))
            return results

        html = resp.text

        # 1) <a href="..."> 링크 추출 (view.do/view_list.php 같은 상세 URL 패턴 우선)
        #    link_selector 가 ID/클래스 기반이면 단순 정규식이 놓칠 수 있으므로
        #    href 안의 "view" 또는 "article" 키워드를 포함한 링크를 폭넓게 수집.
        link_re = re.compile(
            r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>',
            re.IGNORECASE | re.DOTALL,
        )
        candidates: list[tuple[str, str]] = []  # (href, anchor_text)
        for m in link_re.finditer(html):
            href = m.group(1).strip()
            # anchor 내 태그 제거
            text = re.sub(r"<[^>]+>", " ", m.group(2))
            text = re.sub(r"\s+", " ", text).strip()
            if not href or not text or len(text) < 4:
                continue
            # 상세 페이지 패턴 (view.do, article, news, press 등)
            if not re.search(r"(view\.do|article|news|press|board|bbs|pubs|report)", href, re.I):
                continue
            candidates.append((href, text))

        # 2) 키워드 필터링 (anchor text 기준)
        filtered: list[dict] = []
        seen_urls: set[str] = set()
        for href, text in candidates:
            if keywords and not any(kw.lower() in text.lower() for kw in keywords):
                continue
            abs_url = href if href.startswith("http") else (base_url.rstrip("/") + "/" + href.lstrip("/"))
            if abs_url in seen_urls:
                continue
            seen_urls.add(abs_url)
            filtered.append({
                "title": text[:200],
                "link": abs_url,
                "description": "",
                "pub_date": "",
            })
            if len(filtered) >= max_articles:
                break

        logger.info("[%s] HTML list: %d candidates → %d filtered", feed_key, len(candidates), len(filtered))

        if not filtered:
            return results

        feed_dir = dest_dir / feed_key.split("/")[-1]
        feed_dir.mkdir(parents=True, exist_ok=True)

        # 3) 본문 다운로드 (기존 _download_news_article 재사용)
        semaphore = asyncio.Semaphore(2)

        async def _download(article: dict) -> CrawlResult:
            async with semaphore:
                return await self._download_news_article(
                    client, feed_key, article, feed_dir, incremental,
                )

        tasks = [_download(a) for a in filtered]
        downloaded = await asyncio.gather(*tasks, return_exceptions=True)
        for r in downloaded:
            if isinstance(r, CrawlResult):
                # 한국 뉴스는 doc_type 을 korean_news 로 표기
                r.doc_type = "korean_news"
                results.append(r)
            elif isinstance(r, Exception):
                logger.warning("%s 기사 다운로드 예외: %s", feed_key, r)

        return results

    @staticmethod
    def _html_to_text(html: str) -> str:
        """HTML에서 텍스트 추출 (간이 파서)."""
        # script, style 태그 제거
        html = re.sub(r"<script[^>]*>.*?</script>", "", html, flags=re.DOTALL | re.IGNORECASE)
        html = re.sub(r"<style[^>]*>.*?</style>", "", html, flags=re.DOTALL | re.IGNORECASE)
        # HTML 태그 제거
        text = re.sub(r"<[^>]+>", " ", html)
        # HTML 엔티티 디코딩
        text = re.sub(r"&nbsp;", " ", text)
        text = re.sub(r"&amp;", "&", text)
        text = re.sub(r"&lt;", "<", text)
        text = re.sub(r"&gt;", ">", text)
        text = re.sub(r"&quot;", '"', text)
        text = re.sub(r"&#\d+;", "", text)
        # 연속 공백 정리
        text = re.sub(r"\s+", " ", text)
        text = re.sub(r"\n\s*\n", "\n\n", text)
        return text.strip()

    # ─── 벤더 기술 블로그 Crawling ───────────────────────────────────

    async def crawl_vendor_blogs(
        self,
        vendors: dict | None = None,
        max_articles_per_vendor: int = 30,
        *,
        incremental: bool = True,
    ) -> list[CrawlResult]:
        """벤더 기술 블로그에서 기사를 수집.

        Ericsson, Nokia, Samsung, Qualcomm의 공개 기술 문서를 크롤링한다.

        Args:
            vendors: 벤더 설정 (None이면 VENDOR_BLOG_SOURCES).
            max_articles_per_vendor: 벤더당 최대 기사 수.
            incremental: True면 신규 기사만 수집.
        """
        vendors = vendors or VENDOR_BLOG_SOURCES
        results: list[CrawlResult] = []
        client = await self._get_http_client()

        logger.info("벤더 블로그 크롤링 시작: %d 벤더", len(vendors))

        dest_dir = self._output_dir / "vendor_blogs"
        dest_dir.mkdir(parents=True, exist_ok=True)

        for vendor_key, vendor_config in vendors.items():
            try:
                vendor_results = await self._crawl_vendor(
                    client, vendor_key, vendor_config, dest_dir,
                    max_articles_per_vendor, incremental,
                )
                results.extend(vendor_results)
            except Exception as e:
                logger.error("벤더 블로그 크롤링 실패: %s - %s", vendor_config["name"], e)
                self._log_crawl_error(vendor_config.get("blog_url", ""), str(e))

        self._manifest.save(self._manifest_path)
        success_count = sum(1 for r in results if r.success)
        logger.info("벤더 블로그 크롤링 완료: %d/%d 성공", success_count, len(results))
        return results

    async def _crawl_vendor(
        self, client, vendor_key: str, vendor_config: dict,
        dest_dir: Path, max_articles: int, incremental: bool,
    ) -> list[CrawlResult]:
        """단일 벤더의 기술 블로그 크롤링."""
        results: list[CrawlResult] = []
        vendor_dir = dest_dir / vendor_key
        vendor_dir.mkdir(parents=True, exist_ok=True)
        keywords = vendor_config.get("keywords", [])

        articles: list[dict] = []

        # RSS 피드가 있으면 사용
        rss_url = vendor_config.get("rss_url", "")
        if rss_url:
            if not await self._check_robots_txt(rss_url):
                logger.debug("Vendor RSS blocked by robots.txt: %s", rss_url)
            else:
                await self._throttle()
                try:
                    resp = await self._request_with_backoff(
                        client, "get", rss_url, follow_redirects=True
                    )
                    try:
                        root = ET.fromstring(resp.text)
                        for item in root.findall(".//item"):
                            title = item.findtext("title", "").strip()
                            link = item.findtext("link", "").strip()
                            description = item.findtext("description", "").strip()
                            if link and (not keywords or any(
                                kw.lower() in f"{title} {description}".lower() for kw in keywords
                            )):
                                articles.append({"title": title, "link": link, "description": description})
                    except ET.ParseError:
                        pass
                except Exception as e:
                    self._log_crawl_error(rss_url, str(e))

        # RSS에서 결과가 없으면 HTML 크롤링
        if not articles:
            blog_url = vendor_config.get("blog_url", "")
            if blog_url:
                if not await self._check_robots_txt(blog_url):
                    logger.debug("Vendor blog blocked by robots.txt: %s", blog_url)
                else:
                    await self._throttle()
                    try:
                        resp = await self._request_with_backoff(
                            client, "get", blog_url, follow_redirects=True
                        )
                        # PDF 링크 추출
                        pdf_links = re.findall(
                            r'href="([^"]*\.pdf[^"]*)"', resp.text, re.IGNORECASE
                        )
                        for link in pdf_links[:max_articles]:
                            full_url = urljoin(blog_url, link)
                            fname = urlparse(full_url).path.split("/")[-1]
                            articles.append({"title": fname, "link": full_url, "is_pdf": True})

                        # 기사 링크 추출
                        article_links = re.findall(
                            r'href="([^"]*(?:blog|article|report|paper|whitepaper)[^"]*)"',
                            resp.text, re.IGNORECASE,
                        )
                        for link in article_links[:max_articles]:
                            full_url = urljoin(blog_url, link)
                            articles.append({"title": "", "link": full_url})
                    except Exception as e:
                        logger.debug("벤더 블로그 HTML 크롤링 실패: %s - %s", blog_url, e)
                        self._log_crawl_error(blog_url, str(e))

        articles = articles[:max_articles]

        # 기사/PDF 다운로드
        semaphore = asyncio.Semaphore(3)

        async def _download(article: dict) -> CrawlResult:
            async with semaphore:
                if not self._check_daily_limit("vendor"):
                    return CrawlResult(
                        url=article["link"], file_path="", doc_type="vendor_blog",
                        size_bytes=0, success=False, error="Daily limit reached for vendor",
                    )
                if article.get("is_pdf"):
                    return await self._download_generic_pdf(
                        client, article["link"], article["title"],
                        vendor_dir, "vendor_blog",
                        f"vendor/{vendor_key}/{article['title']}",
                        incremental,
                    )
                else:
                    return await self._download_news_article(
                        client, vendor_key, article, vendor_dir, incremental,
                    )

        if articles:
            tasks = [_download(a) for a in articles]
            results = await asyncio.gather(*tasks)

        return list(results)

    # ─── 공통 유틸리티 ───────────────────────────────────────────────

    async def _download_generic_pdf(
        self, client, url: str, filename: str,
        dest_dir: Path, doc_type: str, manifest_key: str,
        incremental: bool,
    ) -> CrawlResult:
        """범용 PDF 다운로드."""
        if not filename or filename == "/":
            filename = urlparse(url).path.split("/")[-1] or "document.pdf"
        if not filename.lower().endswith(".pdf"):
            filename = f"{filename}.pdf"

        dest_path = dest_dir / filename

        if incremental and manifest_key in self._manifest.files and dest_path.exists():
            return CrawlResult(
                url=url, file_path=str(dest_path), doc_type=doc_type,
                size_bytes=self._manifest.files[manifest_key].get("size", 0),
                success=True,
                checksum=self._manifest.files[manifest_key].get("checksum", ""),
            )

        if not await self._check_robots_txt(url):
            logger.debug("PDF download blocked by robots.txt: %s", url)
            return CrawlResult(
                url=url, file_path=str(dest_path), doc_type=doc_type,
                size_bytes=0, success=False, error="Blocked by robots.txt",
            )

        await self._throttle()

        try:
            resp = await self._request_with_backoff(
                client, "get", url, follow_redirects=True
            )
            data = resp.content

            if len(data) < 500:
                return CrawlResult(
                    url=url, file_path=str(dest_path), doc_type=doc_type,
                    size_bytes=0, success=False, error="File too small",
                )

            dest_path.write_bytes(data)
            checksum = hashlib.sha256(data).hexdigest()
            self._manifest.mark_downloaded(manifest_key, str(dest_path), len(data), checksum)

            logger.info("PDF 다운로드 완료: %s (%d bytes)", filename, len(data))
            return CrawlResult(
                url=url, file_path=str(dest_path), doc_type=doc_type,
                size_bytes=len(data), success=True, checksum=checksum,
            )
        except Exception as e:
            self._log_crawl_error(url, str(e))
            return CrawlResult(
                url=url, file_path=str(dest_path), doc_type=doc_type,
                size_bytes=0, success=False, error=str(e),
            )
