"""
PRE-REGISTERED HYPOTHESES — do not edit params after the first run.
The harness hashes each entry and refuses to re-run a changed definition under the same id.
"""

HYPOTHESES = [
    dict(
        id="H0_momentum_demo",
        name="4h return z > +2 -> next 24h positive (price-only baseline)",
        requires=["ret_4h_z"], horizon_h=24, direction=+1, min_n=200,
        signal=lambda r: r.get("ret_4h_z") is not None and r["ret_4h_z"] > 2.0,
        note="DEMO ONLY — shows harness output on seeded candles, not a claim.",
    ),
    dict(
        id="H1_oi_crowding",
        name="OI 4h z > +2 AND funding > 80th pct -> short (crowded longs)",
        requires=["oi_chg_4h_z", "funding_pct"], horizon_h=24, direction=-1, min_n=200,
        signal=lambda r: (r.get("oi_chg_4h_z") is not None and r["oi_chg_4h_z"] > 2.0
                          and r.get("funding_pct") is not None and r["funding_pct"] > 0.80),
    ),
    dict(
        id="H2_short_covering",
        name="price 4h up AND OI 4h down -> weak rally, next 24h negative",
        requires=["ret_4h", "oi_chg_4h"], horizon_h=24, direction=-1, min_n=200,
        signal=lambda r: (r.get("ret_4h") is not None and r["ret_4h"] > 0
                          and r.get("oi_chg_4h") is not None and r["oi_chg_4h"] < 0),
    ),
    dict(
        id="H3_absorption",
        name="price 1h up AND CVD 1h negative -> absorption, next 24h negative",
        requires=["ret_1h", "cvd_1h_z"], horizon_h=24, direction=-1, min_n=200,
        signal=lambda r: (r.get("ret_1h") is not None and r["ret_1h"] > 0
                          and r.get("cvd_1h_z") is not None and r["cvd_1h_z"] < -1.0),
    ),
    dict(
        id="H4_capitulation",
        name="funding < 10th pct AND OI 24h change < -10% -> long (flushed)",
        requires=["funding_pct", "oi_chg_24h"], horizon_h=48, direction=+1, min_n=200,
        signal=lambda r: (r.get("funding_pct") is not None and r["funding_pct"] < 0.10
                          and r.get("oi_chg_24h") is not None and r["oi_chg_24h"] < -0.10),
    ),
    dict(
        id="H6_vwap_reclaim",
        name="price reclaims session VWAP from below -> next 24h positive",
        requires=["reclaim"], horizon_h=24, direction=+1, min_n=200,
        signal=lambda r: r.get("reclaim") is True,
    ),
    dict(
        id="H7_vwap_stretch",
        name="distance from session VWAP z > +2 -> next 24h negative (stretched)",
        requires=["dist_z"], horizon_h=24, direction=-1, min_n=200,
        signal=lambda r: r.get("dist_z") is not None and r["dist_z"] > 2.0,
    ),
    dict(
        id="H5_basis_premium",
        name="basis (mark-oracle)/oracle z > +2 -> short (perp premium)",
        requires=["basis_z"], horizon_h=24, direction=-1, min_n=200,
        signal=lambda r: r.get("basis_z") is not None and r["basis_z"] > 2.0,
    ),
]
