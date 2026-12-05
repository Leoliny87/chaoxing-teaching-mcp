"""Regression tests: teacher course list reads via static-base same-origin fetch.

The new Vue portal keeps re-rendering, so navigating to the live course page and
scraping its DOM gets rejected by BrowserSkill (observation_changed). courses()
must instead fetch the course-list HTML from the host's static base page (the
`on` helper) and parse it, preserving id/cpi/role/name/info.

All data is synthetic; no browser or network is used.
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))

from xuexitong_mcp import bsk as bsk_mod  # noqa: E402
from xuexitong_mcp.config import Config  # noqa: E402
from xuexitong_mcp.xxt import M2, XxtError, make_client  # noqa: E402


@pytest.fixture()
def cfg(tmp_path, monkeypatch):
    lg = logging.getLogger("xuexitong_mcp.bsk")
    for h in list(lg.handlers):
        lg.removeHandler(h)
        h.close()
    monkeypatch.setattr(bsk_mod, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setattr(bsk_mod, "FIXED_BROWSER_INSTANCE", "inst0001")
    c = Config()
    c.log_dir = tmp_path / "logs"
    c.log_level = "WARNING"
    c.settle = 0
    yield c
    for h in list(lg.handlers):
        lg.removeHandler(h)
        h.close()


def _client(cfg):
    return make_client(cfg)


def test_courses_reads_via_static_fetch_and_preserves_role(cfg, monkeypatch):
    c = _client(cfg)
    seen = {}

    def fake_on(host, body, **kw):
        seen["host"] = host
        seen["body"] = body
        return [
            {"id": "100", "cpi": "9", "role": "1", "name": "合成课程", "info": "合成课程 置顶 已结课 林云"},
            {"id": "200", "cpi": "9", "role": "2", "name": "团队课", "info": "团队课 代洪波"},
        ]

    monkeypatch.setattr(c, "on", fake_on)

    def no_nav(*a, **k):
        raise AssertionError("courses() must not navigate to a live (re-rendering) page")

    monkeypatch.setattr(c.b, "navigate", no_nav)

    out = c.courses(refresh=True)

    assert seen["host"] == M2
    assert "courselistdata?courseType=0" in seen["body"]
    assert [x.id for x in out] == ["100", "200"]
    assert out[0].role == "1" and out[1].role == "2"
    assert out[0].name == "合成课程"
    assert out[0].cpi == "9"
    assert out[0].brief()["role"] == "主讲"
    assert out[1].brief()["role"] == "团队教师"


def test_courses_empty_result_raises(cfg, monkeypatch):
    c = _client(cfg)
    monkeypatch.setattr(c, "on", lambda *a, **k: [])
    monkeypatch.setattr(c.b, "navigate", lambda *a, **k: "")
    monkeypatch.setattr(c, "wait_for", lambda *a, **k: [])
    monkeypatch.setattr(c.b, "href", lambda *a, **k: "")
    with pytest.raises(XxtError):
        c.courses(refresh=True)


def test_courses_merges_ct0_ct1_so_student_courses_not_missed(cfg, monkeypatch):
    # Regression (live 2026-11-22): courseType=0 alone returned only 3 courses for a
    # student enrolled in 助手; courseType=1 listed all (incl. 助手, role=0). courses()
    # must request BOTH and merge so no enrolled course is missed for either role.
    c = _client(cfg)
    seen = {}

    def fake_on(host, body, **kw):
        seen["body"] = body
        # shape of the in-browser merge result: CT0 role-bearing + CT1-only (role=0)
        return [
            {"id": "100", "cpi": "9", "role": "2", "name": "课A", "info": ""},
            {"id": "249359480", "cpi": "53693048", "role": "0", "name": "助手", "info": ""},
        ]

    monkeypatch.setattr(c, "on", fake_on)
    monkeypatch.setattr(c.b, "navigate", lambda *a, **k: "")
    out = c.courses(refresh=True)
    assert "courseType=0" in seen["body"] and "courseType=1" in seen["body"]
    ids = [x.id for x in out]
    assert "249359480" in ids  # the student's 助手 must not be dropped
    assert [x for x in out if x.id == "249359480"][0].name == "助手"


@pytest.mark.parametrize("probe", ["session_redirect", "notice_login", "unconfirmed"])
def test_health_distinguishes_login_handoff_from_an_unconfirmed_probe(cfg, monkeypatch, probe):
    c = _client(cfg)
    monkeypatch.setattr(c.b, "doctor", lambda: [{"name": "extension connected", "ok": True}])

    def ensure(**kwargs):
        c.b.session, c.b.tab = "s", 1
        if probe == "session_redirect":
            raise bsk_mod.BskError("login_required", "已跳转到学习通登录页。")

    monkeypatch.setattr(c.b, "ensure_session", ensure)
    monkeypatch.setattr(c, "on", lambda *a, **k: {"login_required": True} if probe == "notice_login" else {"ok": False})
    monkeypatch.setattr(c, "courses", lambda **kw: pytest.fail("course lookup requires a verified login"))
    result = c.health()
    assert result["ok"] is False
    if probe == "unconfirmed":
        assert result["login"] == "未能确认" and "next_tool" not in result
    else:
        assert result["login"] == "未登录" and result["next_tool"] == "login"
        assert result["needs_human"] is False and "已保存" in result["hint"]
        assert result["session"] == {"bound": True}


def test_health_detects_language_via_static_portal_fetch(cfg, monkeypatch):
    from xuexitong_mcp.xxt import NOTICE
    c = _client(cfg)
    monkeypatch.setattr(c.b, "doctor", lambda: [{"name": "x", "ok": True}])

    def ensure(**kw):
        c.b.session, c.b.tab = "s", 1
    monkeypatch.setattr(c.b, "ensure_session", ensure)

    on_calls = []

    def fake_on(host, body, **kw):
        on_calls.append((host, body))
        if host == NOTICE:
            return {"ok": True}
        if "courselistdata" in body:
            return [{"id": str(i), "cpi": "9", "role": "1", "name": f"课{i}", "info": ""} for i in range(60)]
        if "interaction" in body:
            return {"zh": True, "en": False}
        return {}
    monkeypatch.setattr(c, "on", fake_on)
    monkeypatch.setattr(c.b, "navigate", lambda *a, **k: "")

    def fake_here(body, **kw):
        if "__xxtNoAppGuard" in body:
            return {"guard": False, "lang": "zh-CN"}
        return ""
    monkeypatch.setattr(c, "here", fake_here)

    r = c.health()

    assert r["courses"] == 60
    assert r["ui_language"] == "中文"
    assert r["ok"] is False and "防 App 跳转扩展" in r["guard_hint"]
    assert any(h == M2 and "interaction" in b for h, b in on_calls)
