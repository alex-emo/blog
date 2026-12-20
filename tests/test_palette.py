"""主体色推导配色的回归测试：可行性范围、黑白版回退、对比度矩阵与 CSS 生成。"""
from __future__ import annotations

from app import palette


def test_default_seed_is_chromatic_and_valid():
    result = palette.derive_palette("#68D391")
    assert result["mode"] == "chromatic"
    assert result["seed"] == "#68d391"
    assert result["light_accent"]
    assert palette.check_palette(result) == []
    # 关键 token 齐全
    for mode in ("light", "dark"):
        for name in ("page", "surface", "fg", "fg_muted", "accent", "link", "border_control"):
            assert f"{mode}_{name}" in result


def test_chromatic_seeds_pass_contrast_matrix():
    for seed in ("#2f6fed", "#C15A36", "#64748b", "#1e3a5f", "#d6c7b0", "#f59e0b", "#e11d48"):
        result = palette.derive_palette(seed)
        assert result["mode"] == "chromatic", seed
        assert palette.check_palette(result) == [], seed


def test_extreme_seeds_fall_back_to_monochrome():
    for seed in ("#777777", "#000000", "#ffffff"):
        result = palette.derive_palette(seed)
        assert result["mode"] == "monochrome", seed
        assert palette.check_palette(result) == [], seed
    # 极端浅色直接用作浅色页底，极端深色直接用作深色页底
    cream = palette.derive_palette("#F7F5EF")
    assert cream["mode"] == "monochrome"
    assert cream["light_page"] == "#f7f5ef"
    # 中浅极端色（如 #dad7cd）也要能作为页底并通过对比度，不能抛异常
    warm = palette.derive_palette("#dad7cd")
    assert warm["mode"] == "monochrome"
    assert warm["light_page"] == "#dad7cd"
    assert palette.check_palette(warm) == []
    dark = palette.derive_palette("#1A1614")
    assert dark["mode"] == "monochrome"
    assert dark["dark_page"] == "#1a1614"


def test_invalid_seed_uses_default():
    result = palette.derive_palette("not-a-color")
    assert result["mode"] == "chromatic"
    assert result["seed"] == palette.DEFAULT_SEED.lower()


def test_bg_overrides_only_apply_when_contrast_passes():
    combo = palette.derive_palette("#C15A36", light_bg="#F7F5EF", dark_bg="#1A1614")
    assert combo["light_page"] == "#f7f5ef"
    assert combo["dark_page"] == "#1a1614"
    assert palette.check_palette(combo) == []
    # 用纯黑当浅色页底会让正文对比失败，应被忽略
    bad = palette.derive_palette("#C15A36", light_bg="#000000")
    assert bad["light_page"] != "#000000"
    assert palette.check_palette(bad) == []


def test_render_css_fills_every_placeholder():
    css = palette.render_css("#68D391")
    assert "{{" not in css
    assert "c-accent: #229759" in css
    assert "--c-border-control:" in css
    assert "color-scheme: dark" in css


def test_write_palette_atomic(tmp_path):
    target = tmp_path / "palette.css"
    written = palette.write_palette("#68D391", path=target)
    assert written == target
    text = target.read_text(encoding="utf-8")
    assert "主体色种子：#68d391" in text.lower()
    # 没有残留临时文件
    assert [p.name for p in tmp_path.iterdir()] == ["palette.css"]
