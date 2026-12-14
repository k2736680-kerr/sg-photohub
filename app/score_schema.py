"""
与 AI PhotoComparer (v1.3.x) 对齐的评分字段。
分数存 JSON；改标签只需改这里，旧数据不丢；未知 key 自动出现在表尾。
"""

SCORE_FIELDS = [
    {"key": "exp", "label": "曝光", "short": "曝光", "desc": "明暗是否合适，有无过曝欠曝"},
    {"key": "sharp", "label": "清晰度", "short": "清晰", "desc": "边缘与细节锐利程度"},
    {"key": "wb", "label": "白平衡", "short": "白平", "desc": "色温是否偏冷/偏暖"},
    {"key": "dr", "label": "动态范围", "short": "动态", "desc": "高光与暗部同时保留细节"},
    {"key": "shad", "label": "暗部细节", "short": "暗部", "desc": "暗部纹理与层次"},
    {"key": "opt", "label": "光学", "short": "光学", "desc": "紫边/畸变/光学素质"},
    {"key": "sat", "label": "饱和度", "short": "饱和", "desc": "色彩浓淡是否合适"},
    {"key": "light", "label": "亮度细节", "short": "亮细", "desc": "亮部纹理与层次"},
    {"key": "overall", "label": "综合分", "short": "综合", "desc": "最终综合评分（人工复核优先）"},
]

# 角色：对方工具固定四类；未知角色原样显示，上传即出现在筛选里
ROLE_LABELS = {
    "reference": "基准",
    "ours": "我们",
    "rival": "友商",
    "client": "客户",
}
ROLE_COLORS = {
    "reference": "#5fd0c4",
    "ours": "#6c8cff",
    "rival": "#ef9a4d",
    "client": "#b98cf5",
}
MODE_LABELS = {
    "arena": "无基准 · 市场对比",
    "baseline": "有基准 · 开发调优",
}


def role_label(role: str | None) -> str:
    r = (role or "").strip()
    return ROLE_LABELS.get(r, r or "未标注")


def mode_label(mode: str | None) -> str:
    m = (mode or "").strip()
    return MODE_LABELS.get(m, m or "未标注方向")


# 兼容早期看板自定义字段名 → PhotoComparer key
SCORE_ALIASES = {
    "sharpness": "sharp",
    "exposure": "exp",
    "white_balance": "wb",
    "dynamic_range": "dr",
    "noise": "opt",
    "color": "sat",
    "contrast": "dr",
    "detail": "shad",
}

SCORE_LABELS = {f["key"]: f["label"] for f in SCORE_FIELDS}
KNOWN_KEYS = [f["key"] for f in SCORE_FIELDS]


def normalize_scores(raw: dict | None) -> dict:
    if not raw:
        return {}
    out = {}
    for k, v in raw.items():
        key = SCORE_ALIASES.get(str(k).strip(), str(k).strip())
        if not key:
            continue
        try:
            out[key] = round(float(v), 2)
        except (TypeError, ValueError):
            continue
    return out


def ordered_score_rows(samples_scores: list[dict]) -> list[dict]:
    extras: list[str] = []
    seen = set(KNOWN_KEYS)
    for scores in samples_scores:
        for k in scores:
            if k not in seen:
                seen.add(k)
                extras.append(k)

    def make_row(key: str, label: str, desc: str) -> dict:
        score_values = [s.get(key) for s in samples_scores]
        numeric = [v for v in score_values if isinstance(v, (int, float))]
        best = max(numeric) if numeric else None
        return {
            "key": key,
            "label": label,
            "desc": desc,
            "score_values": score_values,
            "best": best,
        }

    rows = [make_row(f["key"], f["label"], f["desc"]) for f in SCORE_FIELDS]
    for key in extras:
        rows.append(make_row(key, key, "自定义字段"))
    return rows
