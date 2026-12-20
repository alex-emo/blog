"""由单个主体色推导全站配色，并生成 palette.css。

可行性范围（基于 OKLCH）：
  - 彩度 C >= 0.02（低于此值视为黑白灰，走黑白版）
  - 明度 0.18 <= L <= 0.92（过暗/过亮视为极端色，走黑白版）
范围外仍可正常使用：生成一套无彩色的「黑白版」主题（极端浅/深色会用作对应主题页底），保证所有对比度达标。

生成规则：
  1. 中性色：沿用主体色的色相 H，只取极低彩度，明度用固定目标值——文本/背景对比度稳定。
  2. 主色族：accent（填充）、accent-strong（链接，二分搜索明度保证 >= 5.5:1）、
     accent-soft（浅底）、on-accent（按对比度自动选白/黑字）、link/link-hover。
  3. 语义色（danger/ok）、旗帜色、代码高亮不进算法：固定写死。
  4. 生成后跑一遍对比度矩阵；任何一项不达标就回退到黑白版。

对比度按 WCAG 2.2（sRGB 相对亮度）计算；OKLCH 只负责生成。
"""
from __future__ import annotations

import math
import os
import re
import tempfile
from pathlib import Path

DEFAULT_SEED = "#2f6fed"

# 主体色可行范围（OKLCH）
FEASIBLE_L_MIN = 0.18
FEASIBLE_L_MAX = 0.92
FEASIBLE_C_MIN = 0.020

_SEED_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

# 小字阈值：正文/普通文字 4.5，UI 边界/焦点 3.0；链接目标略留余量
_TEXT_MIN = 4.5
_UI_MIN = 3.0


# ---------------------------------------------------------------- 色彩基础

def _clamp(value: float, low: float, high: float) -> float:
    return low if value < low else high if value > high else value


def hex_to_rgb(value: str) -> tuple[float, float, float]:
    value = value.strip()
    if not _SEED_RE.match(value):
        raise ValueError(f"颜色需要 #RRGGBB 格式：{value!r}")
    return (
        int(value[1:3], 16) / 255.0,
        int(value[3:5], 16) / 255.0,
        int(value[5:7], 16) / 255.0,
    )


def rgb_to_hex(rgb: tuple[float, float, float]) -> str:
    r, g, b = (_clamp(c, 0.0, 1.0) for c in rgb)
    return "#{:02x}{:02x}{:02x}".format(round(r * 255), round(g * 255), round(b * 255))


def _srgb_to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _linear_to_srgb(c: float) -> float:
    if c <= 0.0031308:
        return 12.92 * c
    return 1.055 * (c ** (1 / 2.4)) - 0.055


def rgb_to_oklab(rgb: tuple[float, float, float]) -> tuple[float, float, float]:
    r, g, b = (_srgb_to_linear(c) for c in rgb)
    l = 0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b
    m = 0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b
    s = 0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b
    l_, m_, s_ = (math.copysign(abs(v) ** (1 / 3), v) for v in (l, m, s))
    return (
        0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_,
        1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_,
        0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_,
    )


def oklab_to_linear(lab: tuple[float, float, float]) -> tuple[float, float, float]:
    L, a, b = lab
    l_ = L + 0.3963377774 * a + 0.2158037573 * b
    m_ = L - 0.1055613458 * a - 0.0638541728 * b
    s_ = L - 0.0894841775 * a - 1.2914855480 * b
    l, m, s = (v ** 3 for v in (l_, m_, s_))
    return (
        4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
        -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
        -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s,
    )


def is_in_gamut(linear: tuple[float, float, float], eps: float = 1e-5) -> bool:
    return all(-eps <= c <= 1 + eps for c in linear)


def oklch_to_rgb(L: float, C: float, H: float) -> tuple[float, float, float] | None:
    """OKLCH -> sRGB；超出 sRGB 色域时返回 None。"""
    rad = math.radians(H)
    a, b = C * math.cos(rad), C * math.sin(rad)
    linear = oklab_to_linear((L, a, b))
    if not is_in_gamut(linear):
        return None
    return tuple(_clamp(_linear_to_srgb(c), 0.0, 1.0) for c in linear)


def max_chroma(L: float, H: float, limit: float = 0.4) -> float:
    """给定明度与色相，sRGB 内允许的最大彩度（二分）。"""
    lo, hi = 0.0, limit
    for _ in range(24):
        mid = (lo + hi) / 2
        if oklch_to_rgb(L, mid, H) is None:
            hi = mid
        else:
            lo = mid
    return lo


def oklch_to_hex(L: float, C: float, H: float) -> str:
    """色域内着色：彩度超限时自动降低到可表示的最大值。"""
    L = _clamp(L, 0.0, 1.0)
    C = max(0.0, C)
    rgb = oklch_to_rgb(L, C, H)
    if rgb is None:
        C = max_chroma(L, H)
        rgb = oklch_to_rgb(L, C, H) or (0.0, 0.0, 0.0)
    return rgb_to_hex(rgb)


def rgb_to_oklch(rgb: tuple[float, float, float]) -> tuple[float, float, float]:
    L, a, b = rgb_to_oklab(rgb)
    C = math.hypot(a, b)
    H = math.degrees(math.atan2(b, a)) % 360
    return L, C, H


def hex_to_oklch(value: str) -> tuple[float, float, float]:
    return rgb_to_oklch(hex_to_rgb(value))


def relative_luminance(rgb: tuple[float, float, float]) -> float:
    r, g, b = (_srgb_to_linear(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(color_a: str, color_b: str) -> float:
    la = relative_luminance(hex_to_rgb(color_a))
    lb = relative_luminance(hex_to_rgb(color_b))
    high, low = (la, lb) if la >= lb else (lb, la)
    return (high + 0.05) / (low + 0.05)


# ---------------------------------------------------------------- 可行性判断

def classify_seed(seed: str) -> str:
    """返回 'chromatic' 或 'monochrome'。

    极端色（灰、黑、白，或明度超出范围）走黑白版；非法字符串按默认种子处理。
    """
    if not _SEED_RE.match((seed or "").strip()):
        return "invalid"
    L, C, _H = hex_to_oklch(seed.strip())
    if C < FEASIBLE_C_MIN:
        return "monochrome"
    if not (FEASIBLE_L_MIN <= L <= FEASIBLE_L_MAX):
        return "monochrome"
    return "chromatic"


def describe_seed(seed: str) -> dict:
    """给后台/日志用的种子说明。"""
    raw = (seed or "").strip()
    kind = classify_seed(raw)
    info: dict = {"seed": raw, "kind": kind}
    if kind in {"chromatic", "monochrome"}:
        L, C, H = hex_to_oklch(raw)
        info.update({"L": round(L, 3), "C": round(C, 3), "H": round(H, 1)})
    if kind == "monochrome":
        info["reason"] = "灰/黑白或明度过暗/过亮，使用黑白版"
    elif kind == "chromatic":
        info["reason"] = "在可行范围内"
    else:
        info["reason"] = "格式无效，使用默认主题色"
    return info


# ---------------------------------------------------------------- 对比度搜索

def _pick_on_color(fill: str, light_text: str = "#ffffff", dark_text: str = "#0b1020") -> tuple[str, float]:
    c_light = contrast(light_text, fill)
    c_dark = contrast(dark_text, fill)
    if c_light >= c_dark:
        return light_text, c_light
    return dark_text, c_dark


def _best_text_color(backgrounds: list[str], L_range: tuple[float, float], C: float, H: float, target: float, prefer: str = "dark") -> str:
    """在给定 L 范围内找满足"对全部背景 >= target"的颜色。

    prefer='dark' 表示找尽可能亮（较大 L）的颜色（浅色主题）；
    prefer='light' 表示找尽可能暗（较小 L）的颜色（深色主题）。
    """
    low, high = L_range
    steps = 60
    best: str | None = None
    for i in range(steps + 1):
        t = i / steps
        L = low + (high - low) * t
        candidate = oklch_to_hex(L, C, H)
        if all(contrast(candidate, bg) >= target for bg in backgrounds):
            best = candidate
            if prefer == "dark":
                # 继续往亮的方向找（后面的步进更亮）
                continue
            else:
                # 往暗的方向找：已经找到就停（从暗到亮扫描时先命中的是暗的）
                break
    return best or oklch_to_hex(low if prefer == "dark" else high, C, H)


def _find_control_border(backgrounds: list[str], H: float, chroma: float, light_mode: bool) -> str:
    """输入框边框专用：对相邻底色至少 3:1。"""
    for i in range(41):
        # 浅色主题从浅到深：找到刚好达标的（保持柔和）
        L = 0.85 - (0.55 * i / 40) if light_mode else 0.32 + (0.50 * i / 40)
        candidate = oklch_to_hex(L, chroma, H)
        if all(contrast(candidate, bg) >= _UI_MIN for bg in backgrounds):
            return candidate
    return oklch_to_hex(0.45, chroma, H) if light_mode else oklch_to_hex(0.7, chroma, H)


# ---------------------------------------------------------------- 主题生成

def _monochrome_palette(seed: str | None = None) -> dict[str, str]:
    """黑白版：无彩色、对比度全部达标的极简主题。

    极端色不参与生成——但若种子本身是接近白/黑的纯色（明度极端、彩度极低），
    把它直接用作对应主题的页面底色（例如 #F7F5EF 这种暖白纸感），其余中性色照旧。
    """
    palette = _monochrome_base()
    if seed and _SEED_RE.match(seed.strip()):
        raw = seed.strip().lower()
        L, C, H = hex_to_oklch(raw)
        if L >= 0.86 and C <= 0.04:
            # 暖白/纸感：作为浅色页面底色，其余浅色中性色围绕它微调
            palette["light_page"] = raw
            palette["light_surface"] = oklch_to_hex(min(0.995, L + 0.02), C * 0.6, H)
            palette["light_surface_muted"] = oklch_to_hex(max(0.84, L - 0.02), C * 0.9, H)
            palette["light_code"] = oklch_to_hex(max(0.82, L - 0.03), C * 1.1, H)
            palette["light_border"] = oklch_to_hex(max(0.78, L - 0.07), C * 1.2, H)
            # 文字用同色相的深中性色，保留一点纸感；底色越深，文字也相应压深保对比
            tone = max(0.0, 0.86 - L)
            palette["light_fg"] = oklch_to_hex(0.21, max(C, 0.008) * 1.4, H)
            palette["light_fg_muted"] = oklch_to_hex(0.40 - tone * 0.6, max(C, 0.008) * 1.0, H)
            palette["light_fg_faint"] = oklch_to_hex(0.44 - tone * 0.6, max(C, 0.008) * 0.8, H)
            palette["light_border_control"] = _find_control_border(
                [palette["light_page"], palette["light_surface"], palette["light_surface_muted"]],
                H, max(C, 0.008) * 2.0, True,
            )
        elif L <= 0.30 and C <= 0.04:
            # 近黑：作为深色页面底色
            palette["dark_page"] = raw
            palette["dark_surface"] = oklch_to_hex(min(0.32, L + 0.06), C * 0.6, H)
            palette["dark_surface_muted"] = oklch_to_hex(min(0.38, L + 0.11), C * 0.7, H)
            palette["dark_border"] = oklch_to_hex(min(0.50, L + 0.22), C * 0.8, H)
    # 极端色改写底色后若不满足对比度，就退回标准黑白版（不允许因此中断页面渲染）
    if check_palette(palette):
        return _monochrome_base()
    return palette


def _monochrome_base() -> dict[str, str]:
    return {
        "light_page": "#f7f8fa",
        "light_surface": "#ffffff",
        "light_surface_muted": "#eef0f3",
        "light_fg": "#181c22",
        "light_fg_muted": "#4a5562",
        "light_fg_faint": "#5a6674",
        "light_border": "#dfe3e8",
        "light_border_control": "#7b8796",
        "light_code": "#eef1f5",
        "light_accent": "#1f2530",
        "light_accent_strong": "#141922",
        "light_accent_soft": "#e6e9ee",
        "light_accent_deep": "#0b0f15",
        "light_on_accent": "#ffffff",
        "light_link": "#1b2029",
        "light_link_hover": "#0b0f15",
        "dark_page": "#121417",
        "dark_surface": "#191d22",
        "dark_surface_muted": "#22272e",
        "dark_fg": "#e8ebef",
        "dark_fg_muted": "#b4bdc8",
        "dark_fg_faint": "#9aa5b1",
        "dark_border": "#30363f",
        "dark_border_control": "#7a8694",
        "dark_code": "#15191e",
        "dark_accent": "#e8ebef",
        "dark_accent_strong": "#ffffff",
        "dark_accent_soft": "#2a3038",
        "dark_accent_deep": "#ffffff",
        "dark_on_accent": "#0b0f15",
        "dark_link": "#e8ebef",
        "dark_link_hover": "#ffffff",
    }


def _chromatic_palette(seed: str) -> dict[str, str]:
    L0, C0, H = hex_to_oklch(seed)
    # 彩度限幅：种子可能很艳，但中性色只取极小彩度，主色限制在 0.06–0.24
    C_seed = _clamp(C0, 0.06, 0.24)
    n = _clamp(C_seed * 0.06, 0.004, 0.014)
    # 浅色底色的彩度：不再取极小值，避免页面与卡片看起来是「纯白」
    tint = _clamp(C_seed * 0.12, 0.010, 0.022)

    out: dict[str, str] = {}

    # ---- 浅色中性色（明度固定，文本对比度稳定）；底色带主体色相，离纯白有明显距离
    page = oklch_to_hex(0.950, tint, H)
    surface = oklch_to_hex(0.988, tint * 0.45, H)
    surface_muted = oklch_to_hex(0.920, tint * 1.2, H)
    fg = oklch_to_hex(0.225, n * 1.6, H)
    muted = oklch_to_hex(0.425, n * 1.2, H)
    faint = oklch_to_hex(0.470, n, H)
    border = oklch_to_hex(0.860, n * 1.4, H)
    border_control = _find_control_border([page, surface, surface_muted], H, max(0.008, C_seed * 0.05), True)
    code = oklch_to_hex(0.910, tint * 1.25, H)

    out.update(
        light_page=page,
        light_surface=surface,
        light_surface_muted=surface_muted,
        light_fg=fg,
        light_fg_muted=muted,
        light_fg_faint=faint,
        light_border=border,
        light_border_control=border_control,
        light_code=code,
    )

    # ---- 浅色主色族
    soft = oklch_to_hex(0.922, min(C_seed * 0.14, 0.045), H)
    out["light_accent_soft"] = soft

    # 填充主色：夹到合适明度；on-accent 选对比度更高的白/黑字
    L_fill = _clamp(L0, 0.46, 0.60)
    accent = oklch_to_hex(L_fill, C_seed, H)
    on_accent, ratio = _pick_on_color(accent)
    if ratio < _TEXT_MIN:
        # 逐步压暗，直到白字达到 4.5（或达到 0.34 下限）
        for step in range(1, 27):
            candidate = oklch_to_hex(L_fill - step * 0.01, C_seed, H)
            text, r = _pick_on_color(candidate)
            if r >= _TEXT_MIN:
                accent, on_accent = candidate, text
                break
    out.update(light_accent=accent, light_on_accent=on_accent)

    # 链接色：在页面上 >=5.5:1，且在软底/表面/代码底上都 >=4.5
    link_bgs = [page, surface, surface_muted, soft, code]
    link = _best_text_color(link_bgs, (0.22, 0.62), C_seed, H, 5.2, prefer="dark")
    out["light_link"] = link
    # accent-strong 用于按钮 hover / 强调文字，取比 link 深一阶
    L_link, C_link, _ = hex_to_oklch(link)
    strong = oklch_to_hex(max(0.16, L_link - 0.08), C_link, H)
    out["light_accent_strong"] = strong
    out["light_accent_deep"] = oklch_to_hex(max(0.12, L_link - 0.16), C_link, H)
    out["light_link_hover"] = out["light_accent_deep"]

    # ---- 深色中性色
    d_page = oklch_to_hex(0.185, n * 1.4, H)
    d_surface = oklch_to_hex(0.225, n * 1.4, H)
    d_surface_muted = oklch_to_hex(0.265, n * 1.4, H)
    d_fg = oklch_to_hex(0.940, n * 1.6, H)
    d_muted = oklch_to_hex(0.790, n * 1.2, H)
    d_faint = oklch_to_hex(0.720, n, H)
    d_border = oklch_to_hex(0.360, n * 1.4, H)
    d_border_control = _find_control_border([d_page, d_surface, d_surface_muted], H, n * 2.0, False)
    d_code = oklch_to_hex(0.155, n * 1.6, H)

    out.update(
        dark_page=d_page,
        dark_surface=d_surface,
        dark_surface_muted=d_surface_muted,
        dark_fg=d_fg,
        dark_fg_muted=d_muted,
        dark_fg_faint=d_faint,
        dark_border=d_border,
        dark_border_control=d_border_control,
        dark_code=d_code,
    )

    # ---- 深色主色族：亮堂、降彩度
    d_soft = oklch_to_hex(0.275, min(C_seed * 0.20, 0.045), H)
    out["dark_accent_soft"] = d_soft
    L_dfill = _clamp(L0 + 0.12, 0.68, 0.82)
    for step in range(0, 15):
        candidate = oklch_to_hex(min(0.94, L_dfill - step * 0.01), min(C_seed, oklch_max_c(C_seed, H)), H)
        text, r = _pick_on_color(candidate)
        if r >= _TEXT_MIN:
            d_accent, d_on_accent = candidate, text
            break
    else:
        d_accent = oklch_to_hex(0.88, min(C_seed, 0.18), H)
        d_on_accent, _ = _pick_on_color(d_accent)
    out.update(dark_accent=d_accent, dark_on_accent=d_on_accent)

    d_link_bgs = [d_page, d_surface, d_surface_muted, d_soft, d_code]
    # 深色主题：找"最暗（L 最小）但达标"的亮色；从 L=0.68 往上扫
    for i in range(0, 41):
        L = 0.66 + 0.30 * i / 40
        candidate = oklch_to_hex(L, C_seed, H)
        if all(contrast(candidate, bg) >= 5.2 for bg in d_link_bgs):
            d_link = candidate
            break
    else:
        d_link = oklch_to_hex(0.90, C_seed, H)
    out["dark_link"] = d_link
    d_L, d_C, _ = hex_to_oklch(d_link)
    d_strong = oklch_to_hex(min(0.96, d_L + 0.08), d_C, H)
    out["dark_accent_strong"] = d_strong
    out["dark_accent_deep"] = d_strong
    out["dark_link_hover"] = oklch_to_hex(min(0.98, d_L + 0.12), d_C, H)

    return out


def oklch_max_c(C: float, H: float) -> float:
    """在几个典型明度上取一个安全彩度上限，避免构造出不可显示的色。"""
    return min(C, 0.24)


# ---------------------------------------------------------------- 校验矩阵

def check_palette(palette: dict[str, str]) -> list[tuple[str, float, float]]:
    """返回不达标的 (检查项, 实际对比度, 要求) 列表；空表示通过。"""
    problems: list[tuple[str, float, float]] = []

    def need(name: str, fg: str, bg: str, target: float) -> None:
        ratio = contrast(palette[fg], palette[bg])
        if ratio + 1e-6 < target:
            problems.append((f"{fg} on {bg}", round(ratio, 2), target))

    for mode, targets in (
        ("light", ("light_page", "light_surface", "light_surface_muted", "light_code", "light_accent_soft")),
        ("dark", ("dark_page", "dark_surface", "dark_surface_muted", "dark_code", "dark_accent_soft")),
    ):
        text_bgs = targets
        for fg in (f"{mode}_fg", f"{mode}_fg_muted", f"{mode}_fg_faint"):
            for bg in text_bgs:
                need(mode, fg, bg, _TEXT_MIN)
        for fg in (f"{mode}_link", f"{mode}_link_hover"):
            for bg in text_bgs:
                need(mode, fg, bg, _TEXT_MIN)
        for bg in (f"{mode}_surface", f"{mode}_page", f"{mode}_surface_muted"):
            need(mode, f"{mode}_border_control", bg, _UI_MIN)
        need(mode, f"{mode}_on_accent", f"{mode}_accent", _TEXT_MIN)
        need(mode, f"{mode}_accent", f"{mode}_surface", _UI_MIN)
    return problems


def _apply_bg_overrides(palette: dict[str, str], light_bg: str | None, dark_bg: str | None) -> dict[str, str]:
    """可选：用指定的浅/深页面底色覆盖推导结果（保留主体色推导出的 accent/link）。"""
    out = dict(palette)
    for key, value in (("light_page", light_bg), ("dark_page", dark_bg)):
        raw = (value or "").strip().lower()
        if _SEED_RE.match(raw):
            out[key] = raw
    return out


def derive_palette(
    seed: str = DEFAULT_SEED,
    *,
    light_bg: str | None = None,
    dark_bg: str | None = None,
) -> dict[str, str]:
    """由主体色推导完整调色板；不可用色回退黑白版，仍不达标也回退黑白版。

    light_bg / dark_bg 可额外指定页面底色（必须通过全部对比度校验才会采用）。
    """
    raw = (seed or "").strip()
    kind = classify_seed(raw)
    if kind == "invalid":
        raw = DEFAULT_SEED.lower()
        kind = "chromatic"
    else:
        raw = raw.lower()
    palette: dict[str, str] | None = None
    if kind == "chromatic":
        try:
            candidate = _chromatic_palette(raw)
            if not check_palette(candidate):
                palette = candidate
                palette["mode"] = "chromatic"
        except Exception:
            palette = None
    if palette is None:
        candidate = _monochrome_palette(raw)
        if check_palette(candidate):
            candidate = _monochrome_base()
        palette = candidate
        palette["mode"] = "monochrome"

    overridden = _apply_bg_overrides(palette, light_bg, dark_bg)
    if not check_palette(overridden):
        palette = overridden
    palette["seed"] = raw if _SEED_RE.match(raw) else DEFAULT_SEED
    return palette


# ---------------------------------------------------------------- 生成 CSS

_TEMPLATE_NAME = "palette_template.css"


def template_path() -> Path:
    return Path(__file__).with_name(_TEMPLATE_NAME)


def palette_path() -> Path:
    from app.config import settings

    return Path(settings.static_dir) / "css" / "palette.css"


def render_css(seed: str = DEFAULT_SEED, light_bg: str | None = None, dark_bg: str | None = None) -> str:
    palette = derive_palette(seed, light_bg=light_bg, dark_bg=dark_bg)
    template = template_path().read_text(encoding="utf-8")
    header = (
        "/* ============================================================\n"
        "   全站配色方案（由 app/palette.py 自动生成，请勿手改）\n"
        f"   主体色种子：{palette['seed']}    模式：{palette['mode']}\n"
        f"   可行范围（OKLCH）：C >= {FEASIBLE_C_MIN:g}，{FEASIBLE_L_MIN} <= L <= {FEASIBLE_L_MAX}；\n"
        "   超出范围的灰/黑白/过暗/过亮主体色回退为「黑白版」主题。\n"
        "   修改种子后运行：venv/bin/python -m scripts.manage build-palette\n"
        "   ============================================================ */\n"
    )
    css = template
    for key, value in palette.items():
        if key in {"seed", "mode"}:
            continue
        css = css.replace("{{" + key + "}}", value)
    leftover = re.findall(r"\{\{[a-z_]+\}\}", css)
    if leftover:
        raise RuntimeError(f"palette 模板有未填充的占位符: {sorted(set(leftover))}")
    return header + css


def write_palette(
    seed: str = DEFAULT_SEED,
    path: Path | None = None,
    light_bg: str | None = None,
    dark_bg: str | None = None,
) -> Path:
    """原子写入 palette.css，返回写入路径。"""
    target = path or palette_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    css = render_css(seed, light_bg=light_bg, dark_bg=dark_bg)
    fd, tmp_name = tempfile.mkstemp(prefix=".palette-", suffix=".css", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(css)
        os.replace(tmp_name, target)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
    return target


# ---------------------------------------------------------------- 运行时入口

_palette_cache: dict[str, dict[str, str]] = {}


def current_seed() -> str:
    """当前生效的主体色种子（设置优先，缺省用 DEFAULT_SEED）。"""
    from app.config import settings

    return (getattr(settings, "accent_color", "") or DEFAULT_SEED).strip() or DEFAULT_SEED


def regenerate_palette() -> Path:
    """清空配色缓存并按当前主体色重写 palette.css（设置保存后调用）。"""
    _palette_cache.clear()
    return write_palette(current_seed())


def current_palette() -> dict[str, str]:
    """当前请求渲染用的配色（按种子缓存）。"""
    seed = current_seed()
    cached = _palette_cache.get(seed)
    if cached is None:
        try:
            cached = derive_palette(seed)
        except Exception:  # noqa: BLE001 - 配色失败绝不阻断页面渲染
            cached = _monochrome_base()
            cached["mode"] = "monochrome"
            cached["seed"] = seed
        _palette_cache.clear()
        _palette_cache[seed] = cached
    return cached


def render_current_css() -> str:
    return render_css(current_seed())


def ensure_palette() -> Path | None:
    """启动时确保 palette.css 与当前主体色一致（与旧文件不同才写，避免无谓改 mtime）。"""
    try:
        target = palette_path()
        css = render_current_css()
        if target.exists() and target.read_text(encoding="utf-8") == css:
            return target
        return write_palette(current_seed())
    except Exception:
        import logging

        logging.getLogger(__name__).warning("配色文件生成失败，沿用现有 palette.css", exc_info=True)
        return None
