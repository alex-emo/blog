"""设置层核心回归：通用默认值、元数据派生 token、palette 默认与重生成接口。"""
from __future__ import annotations

import re

from app import config, palette, site_settings, tokens


def test_config_generic_defaults(monkeypatch):
    """清掉环境变量后，Settings() 应给出不含个人数据的通用默认值。"""
    keys = (
        "SITE_NAME",
        "SITE_DESCRIPTION",
        "SITE_URL",
        "SITE_AUTHOR",
        "SITE_SIGNATURE",
        "SITE_AVATAR",
        "SITE_EMAIL",
        "SITE_X",
        "SITE_TELEGRAM",
        "SITE_GITHUB",
        "SITE_LANGUAGE",
        "ARTICLE_LICENSE_NAME",
        "ARTICLE_LICENSE_URL",
        "CODE_LICENSE_NAME",
        "CODE_LICENSE_URL",
        "ABOUT_SIGNOFF",
        "PRIDE_WINDOW_START",
        "PRIDE_WINDOW_END",
        "ACCENT_COLOR",
    )
    for key in keys:
        monkeypatch.delenv(key, raising=False)

    fresh = config.Settings()
    assert fresh.site_name == "我的博客"
    assert fresh.site_description == "记录技术与生活。"
    assert fresh.site_url == "http://localhost:8000"
    assert fresh.site_author == "站长"
    assert fresh.site_signature == ""
    assert fresh.site_avatar == "/static/img/avatar.png"
    assert fresh.site_email == ""
    assert fresh.site_x == ""
    assert fresh.site_telegram == ""
    assert fresh.site_github == ""
    assert fresh.accent_color == "#2f6fed"
    assert fresh.site_language == "zh-CN"
    assert fresh.article_license_name == "CC BY-NC-ND 4.0"
    assert fresh.article_license_url == "https://creativecommons.org/licenses/by-nc-nd/4.0/"
    assert fresh.code_license_name == "GPL-3.0"
    assert fresh.code_license_url == "https://www.gnu.org/licenses/gpl-3.0.html"
    assert fresh.about_signoff == ""
    assert fresh.pride_window_start == ""
    assert fresh.pride_window_end == ""


def test_config_new_env_overrides(monkeypatch):
    monkeypatch.setenv("SITE_LANGUAGE", "en-US")
    monkeypatch.setenv("ARTICLE_LICENSE_NAME", "MIT")
    monkeypatch.setenv("CODE_LICENSE_NAME", "Apache-2.0")
    monkeypatch.setenv("ABOUT_SIGNOFF", "感谢阅读")
    monkeypatch.setenv("PRIDE_WINDOW_START", "06-01")
    monkeypatch.setenv("PRIDE_WINDOW_END", "06-30")

    fresh = config.Settings()
    assert fresh.site_language == "en-US"
    assert fresh.article_license_name == "MIT"
    assert fresh.code_license_name == "Apache-2.0"
    assert fresh.about_signoff == "感谢阅读"
    assert fresh.pride_window_start == "06-01"
    assert fresh.pride_window_end == "06-30"


def test_style_fields_are_only_token_fields():
    """样式组里只允许 int/float（token 字段），不能混入非 token 字段。"""
    style = [f for f in site_settings.FIELDS if f.group == "样式"]
    assert style, "样式组为空"
    assert {f.kind for f in style} <= {"int", "float"}


def test_tokens_are_derived_from_site_settings_fields():
    style = [f for f in site_settings.FIELDS if f.group == "样式"]
    expected_lengths = tuple(f.key for f in style if f.kind == "int")
    expected_numbers = tuple(f.key for f in style if f.kind == "float")

    assert tokens._LENGTH_TOKENS == expected_lengths
    assert tokens._NUMBER_TOKENS == expected_numbers
    assert len(tokens._LENGTH_TOKENS) == 15
    assert len(tokens._NUMBER_TOKENS) == 7

    values = tokens.css_values()
    assert set(values) == set(expected_lengths) | set(expected_numbers)
    assert values["radius_sm"] == "8"
    assert values["opacity_disabled"] == "0.55"

    # 模板里的每个占位符都能被派生出的 token 覆盖（render_css 会校验残留）
    template = tokens.template_path().read_text(encoding="utf-8")
    placeholders = set(re.findall(r"\{\{([a-z_]+)\}\}", template))
    assert placeholders == set(values)
    assert "{{" not in tokens.render_css()


def test_palette_default_seed_and_doc_range():
    assert palette.DEFAULT_SEED == "#2f6fed"
    result = palette.derive_palette()
    assert result["mode"] == "chromatic"
    assert result["seed"] == "#2f6fed"
    assert palette.check_palette(result) == []

    # 头部注释使用修正后的范围格式
    css = palette.render_css()
    assert "C >= 0.02" in css
    assert "0.18 <= L <= 0.92" in css


def test_regenerate_palette_clears_cache_and_writes(monkeypatch):
    palette.current_palette()  # 填满缓存
    assert palette._palette_cache

    calls: list[str] = []

    def fake_write(seed):
        calls.append(seed)
        return palette.palette_path()

    monkeypatch.setattr(palette, "write_palette", fake_write)
    monkeypatch.setattr(config.settings, "accent_color", "")

    written = palette.regenerate_palette()
    assert written == palette.palette_path()
    assert palette._palette_cache == {}
    assert calls == [palette.DEFAULT_SEED]


def test_save_invalidates_public_cache(monkeypatch):
    calls: list[bool] = []
    monkeypatch.setattr(
        site_settings.pagecache, "invalidate_public_cache", lambda: calls.append(True)
    )
    try:
        site_settings.save({"radius_sm": "10"})
        assert site_settings.settings.radius_sm == 10
        assert calls == [True]
    finally:
        site_settings.save({"radius_sm": ""})
    assert site_settings.settings.radius_sm == site_settings.DEFAULTS["radius_sm"]


def test_admin_settings_page_uses_default_seed_placeholder(client, login):
    response = client.get("/admin/settings")
    assert response.status_code == 200
    assert 'placeholder="#2f6fed"' in response.text


def test_admin_patch_calls_regenerate_palette(client, login, monkeypatch):
    calls: list[bool] = []
    original = palette.regenerate_palette

    def spy():
        calls.append(True)
        return original()

    monkeypatch.setattr(palette, "regenerate_palette", spy)
    try:
        response = client.patch(
            "/api/admin/settings",
            headers=login,
            json={"values": {"radius_sm": "11"}},
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert "fields" in body
        assert calls == [True]
    finally:
        client.patch(
            "/api/admin/settings",
            headers=login,
            json={"values": {"radius_sm": ""}},
        )
