"""设计变量（tokens.css）与后台设置联动的回归测试。"""
from __future__ import annotations

from app import site_settings, tokens


def test_render_css_contains_all_settings_tokens():
    css = tokens.render_css()
    assert "{{" not in css
    for name in (*tokens._LENGTH_TOKENS, *tokens._NUMBER_TOKENS):
        assert "{{" + name + "}}" not in css
    for var in (
        "--radius-xs:", "--radius-sm:", "--radius:", "--radius-lg:",
        "--text-base:", "--wrap:", "--wrap-post:", "--sidebar-width:",
        "--content-width:", "--opacity-disabled:", "--focus-ring-width:",
    ):
        assert var in css
    assert "--radius-sm: 8px;" in css
    assert "--text-base: 16px;" in css
    assert "--opacity-disabled: 0.55;" in css


def test_style_fields_are_registered():
    kinds = {f.key: f.kind for f in site_settings.FIELDS}
    assert kinds["radius_sm"] == "int"
    assert kinds["line_height_base"] == "float"
    assert kinds["opacity_disabled"] == "float"
    assert "样式" in site_settings.GROUP_ORDER


def test_float_field_validation():
    field = site_settings.BY_KEY["opacity_disabled"]
    assert site_settings._coerce(field, "0.5") == 0.5
    try:
        site_settings._coerce(field, "abc")
    except ValueError as exc:
        assert "数字" in str(exc)
    else:
        raise AssertionError("非数字应报错")
    try:
        site_settings._coerce(field, "2")
    except ValueError as exc:
        assert "不能大于" in str(exc)
    else:
        raise AssertionError("超出上限应报错")


def test_admin_patch_regenerates_tokens(client, login):
    try:
        response = client.patch(
            "/api/admin/settings",
            headers=login,
            json={"values": {"radius_sm": "12", "opacity_disabled": "0.45"}},
        )
        assert response.status_code == 200, response.text
        css = tokens.tokens_path().read_text(encoding="utf-8")
        assert "--radius-sm: 12px;" in css
        assert "--opacity-disabled: 0.45;" in css
    finally:
        # 还原默认值（空串 = 删除覆盖）
        client.patch(
            "/api/admin/settings",
            headers=login,
            json={"values": {"radius_sm": "", "opacity_disabled": ""}},
        )
    css = tokens.tokens_path().read_text(encoding="utf-8")
    assert "--radius-sm: 8px;" in css
    assert "--opacity-disabled: 0.55;" in css
