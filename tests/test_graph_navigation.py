"""Settings records and navigation headers may have different native IDs."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))

from xuexitong_mcp.graph_navigation import (add_framework_group, create_framework, find_framework, group_plan,
                                            model_rows, read_framework, read_navigation, selected_model, set_tab,
                                            textbook_context)
from xuexitong_mcp.xxt import Course, XxtError


class GraphAPI:
    course = Course("120", "教材甲", "73", clazz_id="440")

    def _tb_clazz_ctx(self, textbook_id):
        assert textbook_id == "13"
        return {"courseid": "120", "clazzid": "440", "cpi": "73", "_name": "教材甲", "_spa_enc": "not-exported"}

    def _mp(self, course, **kw):
        return {"courseid": course.id, "clazzid": course.clazz_id, "cpi": course.cpi, "ut": "t", **kw}

    def _get(self, path, params):
        assert params["courseid"] == "120" and params["clazzid"] == "440"
        if path.endswith("gettopicsetting"):
            return {"status": True, "data": {"topicCard": "1", "topicModelData": [
                {"id": 101, "modeType": 6, "name": "知识列表", "hide": "0", "style": 8},
                {"id": 105, "modeType": 2, "name": "学习地图", "hide": 1, "style": 1},
            ]}}
        assert path.endswith("getmodelheadlist")
        return {"status": True, "data": {"topicModelList": [
            {"id": 0, "modeType": 6, "name": "知识列表", "hide": 0, "style": 8},
        ]}}


def test_native_settings_and_teacher_header_remain_distinct():
    api = GraphAPI()
    data = read_navigation(api, textbook_context(api, "13"))
    assert data["point_cards_enabled"] is True
    assert [(r["model_id"], r["visible"]) for r in data["settings"]] == [("101", True), ("105", False)]
    assert [r["model_id"] for r in data["teacher_header"]] == ["0"]
    assert "not-exported" not in str(data)


@pytest.mark.parametrize("payload", [None, {"status": False}, {"status": True, "data": []},
                                     {"status": True, "data": {"topicModelList": [{}]}}])
def test_failed_or_malformed_graph_reads_are_not_empty_results(payload):
    with pytest.raises(XxtError):
        model_rows(payload, "topicModelList")


def test_unreported_visibility_stays_unknown():
    data = model_rows({"status": True, "data": {"list": [{"name": "探索", "modeType": 0}]}}, "list")
    assert data[0]["visible"] is None and data[0]["model_id"] is None


def test_textbook_requires_a_live_class_context(monkeypatch):
    api = GraphAPI()
    monkeypatch.setattr(api, "_tb_clazz_ctx", lambda _: {"courseid": "120", "clazzid": "0", "cpi": "73"})
    with pytest.raises(XxtError):
        textbook_context(api, "13")


def test_configured_tab_only_and_no_write_when_visible():
    api = GraphAPI()
    before = read_navigation(api, api.course)
    assert set_tab(api, api.course, before, "101", True)["changed"] is False
    for bad_id in ("0", "999", "-1", ""):
        with pytest.raises(XxtError):
            selected_model(before, bad_id)
    before["settings"].append(before["settings"][0])
    with pytest.raises(XxtError):
        selected_model(before, "101")


@pytest.mark.parametrize("sibling_changed", [False, True])
def test_single_write_verifies_target_and_siblings(sibling_changed, monkeypatch):
    api = GraphAPI()
    before = read_navigation(api, api.course)
    writes = []
    def write(host, js, *, retry_safe):
        assert retry_safe is False and '"topicModeoId": "105"' in js and '"hide": 0' in js
        writes.append(host)
        return {"status": True}
    monkeypatch.setattr(api, "on", write, raising=False)
    get = api._get
    def after(path, params):
        data = get(path, params)
        if path.endswith("gettopicsetting"):
            rows = data["data"]["topicModelData"]
            rows[1]["hide"] = 0
            if sibling_changed:
                rows[0]["hide"] = 1
        return data
    monkeypatch.setattr(api, "_get", after)
    result = set_tab(api, api.course, before, "105", True)
    assert len(writes) == 1 and result["ok"] is (not sibling_changed)


def test_framework_rejects_ambiguous_name_and_uses_ui_length():
    api = GraphAPI()
    before = read_navigation(api, api.course)
    for invalid in ("", "知识列表", "换\n行", "a" * 11, "a" * 9 + "🌿", " 前后空格"):
        with pytest.raises(XxtError):
            find_framework(before, invalid)
    assert find_framework(before, "a" * 8 + "🌿") is None


def test_framework_creation_reads_back_and_repeat_is_idempotent(monkeypatch):
    api = GraphAPI()
    name = "成果复核"
    initial = read_navigation(api, api.course)
    writes = []

    def write(host, js, *, retry_safe):
        assert retry_safe is False and 'addtopicmodel' in js and '"addTopicType": 0' in js
        writes.append(host)
        return {"status": True}

    get = api._get
    def read(path, params):
        payload = get(path, params)
        if writes and path.endswith("gettopicsetting"):
            payload["data"]["topicModelData"].append({"id": 150, "name": name, "modeType": 0, "style": 1, "hide": 0})
        return payload

    monkeypatch.setattr(api, "on", write, raising=False)
    monkeypatch.setattr(api, "_get", read)
    assert create_framework(api, api.course, initial, name)["model"]["model_id"] == "150"
    result = create_framework(api, api.course, read_navigation(api, api.course), name)
    assert result["created"] is False and len(writes) == 1


class FrameworkAPI(GraphAPI):
    model = {"mode_type": 0, "model_id": "150", "style": 1, "name": "成果复核", "visible": True}
    def __init__(self):
        self.groups = []
        self.writes = []
        self.partial = False

    def _get(self, path, params):
        assert params["clazzid"] == self.course.clazz_id and path.endswith("getframemodeldata")
        rows = ([{"id": 12, "type": 1, "name": "主分类", "children": [
            {"id": 24, "type": 0, "name": "观察"}, {"id": 25, "type": 0, "name": "复核"}]}]
                if str(params["topicModelId"]) == "0" else self.groups)
        return {"status": True, "data": {"topicdata": rows}}

    def _post(self, path, params):
        assert params["topicModelId"] == "150" and params["clazzId"] == self.course.clazz_id
        self.writes.append(path)
        if path.endswith("/addtopic"):
            assert params["curOperateTopicId"] == 0 and params["addNodeType"] == 1
            self.groups.append({"id": 42, "type": 1, "name": params["topic"], "children": []})
        else:
            assert params["curOperateTopicId"] == "42" and params["addTopicType"] == 1
            for pid in params["citeTopicIds"].split(","):
                if self.partial and pid == "25":
                    continue
                self.groups[0]["children"].append({"id": int(pid) + 100, "realTopicId": int(pid),
                                                  "type": 0, "name": {"24": "观察", "25": "复核"}[pid]})
        return {"status": True}


def test_append_preserves_source_ids_and_recovers_from_partial_native_save():
    api = FrameworkAPI()
    def plan():
        return group_plan(api, api.course, api.model, "核对成果", ["24", "25"])
    api.partial = True
    result = add_framework_group(api, api.course, api.model, plan())
    assert result["ok"] is False and result["missing"] == ["25"]
    api.partial = False
    assert add_framework_group(api, api.course, api.model, plan())["ok"]
    assert add_framework_group(api, api.course, api.model, plan())["changed"] is False
    tree = read_framework(api, api.course, api.model)["nodes"]
    assert [(r["node_id"], r["source_point_id"]) for r in tree[0]["children"]] == [("124", "24"), ("125", "25")]
    assert len(api.writes) == 3


@pytest.mark.parametrize("point_ids", [[], ["24", "24"], ["12"], ["404"]])
def test_invalid_references_do_not_write(point_ids):
    api = FrameworkAPI()
    with pytest.raises(XxtError):
        group_plan(api, api.course, api.model, "分类", point_ids)
    assert not api.writes
