"""Native graph settings and the separate graph navigation header."""
from __future__ import annotations

import json

from .xxt import M2, Course, XxtError

BASE = "/mooc2-ans/coursetopic/"


def textbook_context(api, textbook_id):
    ctx = api._tb_clazz_ctx(textbook_id)
    course_id, class_id, cpi = (str(ctx.get(key) or "") for key in ("courseid", "clazzid", "cpi"))
    if not all(value.isascii() and value.isdecimal() and int(value) > 0 for value in (course_id, class_id, cpi)):
        raise XxtError("未从教材目录取得完整的课程和班级上下文。")
    return Course(course_id, str(ctx.get("_name") or ""), cpi, clazz_id=class_id)


def flag(value):
    if value in (True, 1, "1"):
        return True
    if value in (False, 0, "0"):
        return False
    return None


def visible(row):
    hidden = flag(row.get("hide"))
    return not hidden if hidden is not None else None


def model_rows(payload, field):
    data = payload.get("data") if isinstance(payload, dict) and payload.get("status") is True else None
    rows = data.get(field) if isinstance(data, dict) else None
    if not isinstance(rows, list) or not all(isinstance(r, dict) and r.get("name") and "modeType" in r for r in rows):
        raise XxtError("未能读取完整的图谱设置或导航列表。")
    return [{
        "model_id": str(r["id"]) if r.get("id") is not None else None,
        "mode_type": r["modeType"], "name": r["name"], "style": r.get("style"), "visible": visible(r),
    } for r in rows]


def read_navigation(api, course):
    params = api._mp(course)
    settings = api._get(BASE + "gettopicsetting", {**params, "topicModelId": 0})
    models = model_rows(settings, "topicModelData")
    header = api._get(BASE + "getmodelheadlist", params)
    switches = settings["data"].get("switchStatusData") or {}
    return {
        "course_id": course.id, "class_id": course.clazz_id,
        "point_cards_enabled": flag(settings["data"].get("topicCard")),
        "settings": models, "teacher_header": model_rows(header, "topicModelList"),
        "features": {key: flag(switches.get(key)) for key in (
            "allowSetLearnMap", "allowSetProblemMap", "allowSettargetMap", "allowSetIdeologicalMap",
            "allowSetPositionMapStatus", "problemMapStatus", "targetMapStatus", "ideologicalStatus",
        )},
    }


def selected_model(navigation, model_id):
    mid = str(model_id)
    matches = [r for r in navigation["settings"] if r["model_id"] == mid]
    if not mid.isascii() or not mid.isdecimal() or int(mid) == 0 or len(matches) != 1:
        raise XxtError("请选择当前图谱设置中唯一的正整数编号。")
    if matches[0]["visible"] is None:
        raise XxtError("平台没有返回该入口的显隐状态。")
    return matches[0]


def _write_once(api, path, params):
    return api.on(M2, """const r=await fetch(%s+'?'+new URLSearchParams(%s),
        {credentials:'include',cache:'no-store'});return await r.json();""" %
                  (json.dumps(BASE + path), json.dumps(params, ensure_ascii=False)), retry_safe=False)


def set_tab(api, course, before, model_id, show):
    row = selected_model(before, model_id)
    if row["visible"] is show:
        return {"ok": True, "changed": False, "model": row}
    params = {"courseid": str(course.id), "cpi": str(course.cpi),
              "hide": 0 if show else 1, "topicModeoId": row["model_id"]}
    receipt = _write_once(api, "updatetopicmodelhide", params)
    after = read_navigation(api, course)
    observed = selected_model(after, model_id)
    others_before = {r["model_id"]: r for r in before["settings"] if r["model_id"] != row["model_id"]}
    others_after = {r["model_id"]: r for r in after["settings"] if r["model_id"] != row["model_id"]}
    ok = (isinstance(receipt, dict) and receipt.get("status") is True and observed["visible"] is show
          and others_before == others_after and observed["name"] == row["name"] and observed["mode_type"] == row["mode_type"])
    if not ok:
        return {"ok": False, "write_outcome": "unknown", "model": observed,
                "error": "回读与本次设置的预期不符，请在图谱设置中核对。"}
    return {"ok": True, "changed": True, "model": observed}


def find_framework(navigation, name):
    if not name or name != name.strip() or len(name.encode("utf-16-le")) > 20 or any(ord(c) < 32 for c in name):
        raise XxtError("自定义图谱名称须为 1 至 10 个字符，请去除首尾空格和换行。")
    matches = [r for r in navigation["settings"] if r["name"] == name]
    if not matches:
        return None
    if len(matches) != 1 or str(matches[0]["mode_type"]) != "0" or str(matches[0]["style"]) != "1":
        raise XxtError("已有同名图谱，无法唯一确认自定义框架图。")
    return selected_model(navigation, matches[0]["model_id"])


def create_framework(api, course, before, name):
    existing = find_framework(before, name)
    if existing:
        return {"ok": True, "created": False, "model": existing}
    receipt = _write_once(api, "addtopicmodel", {"courseid": str(course.id), "cpi": str(course.cpi),
                                                "name": name, "addTopicType": 0, "style": 1})
    after = read_navigation(api, course)
    model = find_framework(after, name)
    if model:
        remaining = [r for r in after["settings"] if r["model_id"] != model["model_id"]]
        by_id = lambda rows: {r["model_id"]: r for r in rows}
        if isinstance(receipt, dict) and receipt.get("status") is True and by_id(remaining) == by_id(before["settings"]):
            return {"ok": True, "created": True, "model": model}
    return {"ok": False, "write_outcome": "unknown", "model": model, "error": "新增结果未核实，请回读图谱设置。"}


def frame_nodes(api, course, model_id):
    payload = api._get(BASE + "getframemodeldata", api._mp(course, topicModelId=model_id, getLabelData=1))
    def nodes(rows):
        if not isinstance(rows, list):
            raise XxtError("框架图结构读取失败。")
        result = []
        for row in rows:
            if not isinstance(row, dict) or not row.get("id") or not row.get("name") or str(row.get("type")) not in ("0", "1"):
                raise XxtError("框架图节点缺少编号、名称或类型。")
            source = str(row.get("realTopicId") or "0")
            result.append({"node_id": str(row["id"]), "name": row["name"],
                           "kind": "分类" if str(row["type"]) == "1" else "知识点",
                           "source_point_id": source if source.isascii() and source.isdecimal() and int(source) > 0 else None,
                           "children": nodes(row.get("children") or [])})
        return result
    if not isinstance(payload, dict) or payload.get("status") is not True or not isinstance(payload.get("data"), dict):
        raise XxtError("未取得原生框架图。")
    return nodes(payload["data"].get("topicdata"))


def read_framework(api, course, model):
    if str(model["mode_type"]) != "0" or str(model["style"]) != "1":
        raise XxtError("请选择当前课程中框架样式的自定义图谱。")
    return {"model": model, "nodes": frame_nodes(api, course, model["model_id"])}


def group_plan(api, course, model, group, point_ids):
    if not group or group.strip() != group or any(ord(c) < 32 for c in group):
        raise XxtError("请提供完整的分类名称。")
    if not point_ids or len(set(point_ids)) != len(point_ids):
        raise XxtError("请至少选一个原知识点，且编号不能重复。")
    def leaves(rows):
        for row in rows:
            if row["kind"] == "知识点":
                yield row
            yield from leaves(row["children"])
    source = {r["node_id"]: r["name"] for r in leaves(frame_nodes(api, course, 0))}
    if any(pid not in source for pid in point_ids):
        raise XxtError("所选编号中有分类或不属于本课程的知识点。")
    tree = read_framework(api, course, model)["nodes"]
    matches = [row for row in tree if row["name"] == group]
    if len(matches) > 1 or (matches and matches[0]["kind"] != "分类"):
        raise XxtError("图谱中有重名或非分类的目标节点。")
    parent = matches[0] if matches else None
    existing = {r["source_point_id"] for r in (parent or {}).get("children", [])}
    return {"group": group, "parent_id": parent["node_id"] if parent else None,
            "points": [{"id": pid, "name": source[pid]} for pid in point_ids],
            "missing": [pid for pid in point_ids if pid not in existing], "before": tree}


def add_framework_group(api, course, model, plan):
    points = [p["id"] for p in plan["points"]]
    if not plan["missing"]:
        return {"ok": True, "changed": False, "group": plan["group"], "parent_id": plan["parent_id"]}
    params = {"courseid": str(course.id), "clazzId": str(course.clazz_id),
              "cpi": str(course.cpi), "topicModelId": model["model_id"]}
    group = plan["group"]
    parent_id = plan["parent_id"]
    if parent_id is None:
        result = api._post("/mooc2-ans/questionBankTopic/addtopic",
                           {**params, "topic": group, "addTopicType": 1, "curOperateTopicId": 0,
                            "addNodeType": 1, "citeTopicId": 0, "isAbilityPoint": ""})
        created = group_plan(api, course, model, group, points)
        parent_id = created["parent_id"]
        if not parent_id or not isinstance(result, dict) or result.get("status") is not True:
            return {"ok": False, "write_outcome": "unknown", "error": "未确认分类创建结果，请重新读取框架图。"}
        if [n for n in created["before"] if n["node_id"] != parent_id] != plan["before"] or created["missing"] != plan["missing"]:
            raise XxtError("图谱结构发生变化，请重新预演。")
    result = api._post("/mooc2-ans/questionBankTopic/batch-add-cite-topic",
                       {**params, "curOperateTopicId": parent_id, "addTopicType": 1, "citeTopicIds": ",".join(plan["missing"])})
    after = group_plan(api, course, model, group, points)
    by_id = {r["node_id"]: r for r in after["before"]}
    unchanged = all(by_id.get(r["node_id"]) == r for r in plan["before"] if r["node_id"] != parent_id)
    old = next((r["children"] for r in plan["before"] if r["node_id"] == parent_id), [])
    children = by_id.get(parent_id, {}).get("children", [])
    added = [r for r in children if r["node_id"] not in {n["node_id"] for n in old}]
    expected = {(p["id"], p["name"]) for p in plan["points"] if p["id"] in plan["missing"]}
    verified = (len(added) == len(expected) and {(r["source_point_id"], r["name"]) for r in added} == expected
                and all(n in children for n in old) and after["parent_id"] == parent_id and not after["missing"])
    if not (isinstance(result, dict) and result.get("status") is True and unchanged and verified):
        return {"ok": False, "write_outcome": "unknown", "missing": after["missing"],
                "error": "引用结果待核，请从框架图回读后再预演。"}
    return {"ok": True, "changed": True, "group": group, "parent_id": parent_id, "references": added}
