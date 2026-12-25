"""Local project folders and explicitly attached, versioned text references."""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field

from lens.rules import Strict

from .lens import guard, key, one, put, store
from .lens_research import records

router = APIRouter(prefix="/api/lens/projects", dependencies=[Depends(guard)])


class Folder(Strict):
    name: str = Field(min_length=1, max_length=50)
    id: str | None = None
    archived: bool = False
    pinned: bool = False


class Note(Strict):
    name: str = Field(min_length=1, max_length=100)
    text: str = Field(min_length=1, max_length=12000)
    id: str | None = None
    revision: str = ""


class Thread(Strict):
    title: str = Field(default="", max_length=80)
    project: str = ""
    archived: bool = False
    pinned: bool = False


def active(db, pid):
    project = one(db, "project", pid)
    if project["archived"]:
        raise HTTPException(409, "请先恢复已归档项目")
    return project


def timestamp():
    return datetime.now().isoformat(timespec="seconds")


def folders(db):
    items = records(db, "project")
    # Older workspaces identified project memories by name only.
    names = {x["name"] for x in items}
    for m in records(db, "memory"):
        if m["project"] and m["project"] not in names:
            p = Folder(id=key(), name=m["project"]).model_dump()
            names.add(p["name"])
            put(db, "project", p)
            items.append(p)
    return items


@router.get("")
def projects():
    with store() as db:
        items = folders(db)
        counts = {}
        for f in records(db, "reference"):
            counts[f["project"]] = counts.get(f["project"], 0) + 1
        return [dict(**x, files=counts.get(x["id"], 0)) for x in items]


@router.post("")
def save_project(body: Folder):
    name = body.name.strip()
    with store() as db:
        if not name or any(x["name"] == name and x["id"] != body.id for x in folders(db)):
            raise HTTPException(422, "请输入不重复的项目名")
        if body.id:
            old = one(db, "project", body.id)
            if name != old["name"]:
                for m in records(db, "memory"):
                    if m["scope"] == "project" and m["project"] == old["name"]:
                        put(db, "memory", dict(m, project=name))
        item = dict(body.model_dump(), id=body.id or key(), name=name)
        put(db, "project", item)
        return item


@router.post("/{pid}/delete")
def delete_project(pid: str):
    with store() as db:
        p = one(db, "project", pid)
        if any(x["project"] == pid for kind in ("thread", "reference", "experience") for x in records(db, kind)) or any(
            m["project"] == p["name"] for m in records(db, "memory")
        ):
            raise HTTPException(409, "项目中仍有对话、文件、研究经验或记忆。请先移出或删除，或将整个项目归档。")
        db.execute("DELETE FROM records WHERE kind='project' AND id=?", (pid,))
    return dict(ok=True)


@router.get("/{pid}/files")
def files(pid: str):
    with store() as db:
        active(db, pid)
        return [x for x in records(db, "reference") if x["project"] == pid]


def reference(db, pid, uid, revision):
    f = one(db, "reference", uid)
    if f["project"] != pid or f["revision"] != revision:
        raise HTTPException(409, "项目文件已变化，请重新打开项目并选择文件。")
    return f


@router.post("/{pid}/files")
def save_file(pid: str, body: Note):
    name = body.name.strip()
    if (
        not name
        or not body.text.strip()
        or "\x00" in body.text
        or any(c in name for c in "/\\\n\r")
        or not name.lower().endswith((".md", ".txt", ".csv", ".json"))
    ):
        raise HTTPException(422, "请输入有效的 TXT、Markdown、CSV 或 JSON 文本文件")
    with store() as db:
        active(db, pid)
        if body.id:
            reference(db, pid, body.id, body.revision)
        if any(x["project"] == pid and x["id"] != body.id and x["name"] == name for x in records(db, "reference")):
            raise HTTPException(409, "已有同名文件，请更名或打开原文件编辑")
        item = dict(id=body.id or key(), name=name, text=body.text, project=pid, revision=key(), updated=timestamp())
        put(db, "reference", item)
        return item


@router.post("/{pid}/files/{uid}/{revision}/delete")
def delete_file(pid: str, uid: str, revision: str):
    with store() as db:
        active(db, pid)
        reference(db, pid, uid, revision)
        db.execute("DELETE FROM records WHERE kind='reference' AND id=?", (uid,))
    return dict(ok=True)


def attachments(db, req):
    if not req.project_id:
        if req.files:
            raise HTTPException(422, "引用文件需指定项目")
        return []
    p = active(db, req.project_id)
    if req.context.scope == "project" and req.context.project != p["name"]:
        raise HTTPException(409, "记忆与当前项目不匹配，请重新选择")
    result = []
    for token in dict.fromkeys(req.files):
        uid, _, rev = token.partition(":")
        f = reference(db, p["id"], uid, rev)
        result.append(dict(name=f["name"], text=f["text"], revision=rev))
    if sum(len(x["text"]) for x in result) > 12000:
        raise HTTPException(422, "本轮引用合计不能超过 12000 字")
    if result and not req.use_model:
        raise HTTPException(422, "请启用大模型解读附件，或移除引用后使用本机规则。")
    return result
