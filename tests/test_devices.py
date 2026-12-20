"""后台设备白名单测试：未绑定设备被挡、一次性设备码绑定、撤销后立即失效。"""
from __future__ import annotations

from fastapi.testclient import TestClient

from app import devices
from app.database import SessionLocal
from app.main import app


def _new_device_code(name: str = "测试设备") -> tuple[str, str]:
    with SessionLocal() as db:
        device, code = devices.create_device(db, name)
    return device.id, code


def test_untrusted_device_is_blocked(client):
    fresh = TestClient(app)
    page = fresh.get("/admin", follow_redirects=False)
    assert page.status_code == 303
    assert "/admin/login" in page.headers["location"]
    assert "device=required" in page.headers["location"]

    login = fresh.post(
        "/api/admin/login", json={"username": "admin", "password": "test-password"}
    )
    assert login.status_code == 403
    assert "设备" in login.json()["detail"]

    # 登录页与设备绑定页本身可以访问，方便新设备出示提示/输入设备码
    assert fresh.get("/admin/login").status_code == 200
    device_page = fresh.get("/admin/device")
    assert device_page.status_code == 200
    assert "设备码" in device_page.text


def test_enroll_with_one_time_code_and_revoke(client):
    fresh = TestClient(app)
    device_id, code = _new_device_code("我的电脑")

    bad = fresh.post("/admin/device", data={"code": "wrong-code", "next": "/admin"})
    assert bad.status_code == 400
    assert "无效" in bad.text

    enrolled = fresh.post(
        "/admin/device", data={"code": code, "next": "/admin"}, follow_redirects=False
    )
    assert enrolled.status_code == 303
    assert enrolled.headers["location"] == "/admin"

    # 一次性设备码不能重复使用
    again = fresh.post("/admin/device", data={"code": code})
    assert again.status_code == 400

    # 绑定后可以正常登录后台
    login = fresh.post(
        "/api/admin/login", json={"username": "admin", "password": "test-password"}
    )
    assert login.status_code == 200, login.text
    assert fresh.get("/api/admin/posts").status_code == 200

    # 从服务器命令行移除设备后，已登录会话也立即被挡
    with SessionLocal() as db:
        removed = devices.remove_device(db, device_id)
    assert removed is not None
    assert fresh.get("/api/admin/posts").status_code == 403
    redirect = fresh.get("/admin", follow_redirects=False)
    assert redirect.status_code == 303
    assert "device=required" in redirect.headers["location"]


def test_device_list_and_remove_by_name(client):
    device_id, _code = _new_device_code("待移除设备")
    with SessionLocal() as db:
        ids = {d.id for d in devices.list_devices(db)}
        assert device_id in ids
        removed = devices.remove_device(db, "待移除设备")
        assert removed is not None and removed.id == device_id
        assert devices.remove_device(db, "不存在的设备") is None
