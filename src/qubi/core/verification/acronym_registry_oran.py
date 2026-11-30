"""자동 수집된 공식 약어 (O-RAN + textbook corpus). 수동 수정 금지.

출처: O-RAN + textbook corpus. 갱신 시 `scripts/data/harvest_acronyms.py` 재실행.
총 201개 약어.
"""

from __future__ import annotations

ORAN_ACRONYMS: frozenset[str] = frozenset({
    'A/B', 'A4/A5', 'AI-ML', 'AI/ML', 'AKA', 'AMF', 'API', 'ASM', 'ASM1', 'ASM2',
    'ASM3', 'ASM4', 'BESS', 'BLER', 'BPL', 'BWP', 'CIO', 'CO2', 'CONNECTED', 'CONTROL',
    'CPRI', 'CPU', 'CSI', 'CSI-RS', 'CUS', 'DAC', 'DCI', 'DFT', 'DL/UL', 'DMRS',
    'DOCOMO', 'DPD', 'DPDK', 'DRB', 'DRX', 'DTX', 'E2AP', 'E2SM', 'E2SM-CCC', 'E2SM-KPM',
    'E2SM-NI', 'E2SM-RC', 'EAP-AKA', 'EEPS', 'EPC', 'EPS', 'ERE', 'ESG', 'ESS', 'ETSI',
    'FCAPS', 'FDD', 'FFT', 'FPGA', 'FR1', 'FR2', 'GBR', 'GNN', 'GNSS', 'GSM',
    'GSMA', 'GTP-U', 'HAC', 'HARQ', 'HPBW', 'HTTP/2', 'HVDC', 'IDC', 'IDLE', 'IEEE',
    'IMS', 'IMT-2030', 'INACTIVE', 'INSERT', 'ISAC', 'ITU-R', 'ITU-T', 'JSON', 'K-RE100', 'KPI',
    'LBO', 'LCMV', 'LDPC', 'LLS', 'LSTM', 'LTE', 'MAC', 'MAPE', 'MCS', 'MEC',
    'MIMO', 'MME', 'MMSE', 'MU-MIMO', 'MVDR', 'N-1', 'N32', 'NAS', 'NEC', 'NEE',
    'NES', 'NESAS', 'NETCONF', 'NGMN', 'NIC', 'NID', 'NRM', 'NSA', 'NTN', 'NTT',
    'O-CU', 'O-CU-CP', 'O-CU-UP', 'O-CU/O-DU', 'O-DU', 'O-RAN', 'O-RU', 'O-RU/O-DU', 'OAD', 'OAM',
    'OFDM', 'OFF', 'ON/OFF', 'OTIC', 'PBCH', 'PCI', 'PDCCH', 'PDCP', 'PDSCH', 'PDU',
    'PEE', 'PHY', 'PLL', 'POLICY', 'PRACH', 'PRB', 'PSM', 'PSS', 'PTP', 'PUE',
    'QPSK', 'RACH', 'RAN', 'RAT', 'RE100', 'REC', 'REPORT', 'RIC', 'RLC', 'RRC',
    'RRM', 'RSRP', 'RTT', 'S-NSSAI', 'S1AP', 'SBA', 'SBI', 'SCS', 'SCTP', 'SDAP',
    'SIB1', 'SINR', 'SKT', 'SLA', 'SMF', 'SMI', 'SMO', 'SNOW', 'SR-IOV', 'SRS',
    'SSB', 'SSS', 'T3324', 'T3412', 'T3513', 'TDD', 'TIFG', 'TLS', 'TSN', 'TXRU',
    'UL/DL', 'ULA', 'UMTS', 'UPF', 'UPS', 'URLLC', 'USIM', 'V2X', 'VES', 'VLAN',
    'WDM', 'WG1', 'WG10', 'WG11', 'WG2', 'WG3', 'WG4', 'WG5', 'WG6', 'XRES',
    'YANG',
})
