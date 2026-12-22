"""Small, non-secret preferences belonging to one workbench database."""
import re

CHOICES = {
    "start": ("auto", "custom", "legacy", "web", "cli"),
    "participation": ("auto", "guided", "manual"),
    "review": ("auto", "strict"),
    "sort": ("recent", "name"),
    "theme": ("light", "dark", "system"),
    "size": ("normal", "large", "compact"),
    "accent": ("blue", "purple", "amber"),
    "typeface": ("system", "sans", "serif"),
    "notifications": ("always", "background", "never"),
    "sendKey": ("modifier", "enter"),
}
TOGGLES = {"motion", "sound", "notifyFinish", "notifyReview", "offlineIntro", "sidebarHidden"}
LISTS = {"archived", "pinned", "agentFavorites"}


def preferences(store, patch=None):
    if patch is None:
        return store.read().get("preferences", {})
    if not isinstance(patch, dict) or not patch:
        raise ValueError("请提供要更新的偏好设置。")
    for key, value in patch.items():
        if key in CHOICES and value in CHOICES[key]:
            continue
        if key in TOGGLES and type(value) is bool:
            continue
        if key == "requestLimit" and type(value) is int and 1 <= value <= 1000:
            continue
        if key == "projectNames" and isinstance(value, dict) and len(value) <= 500:
            if all(isinstance(project, str) and re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", project)
                   and isinstance(name, str) and name.strip() == name and 1 <= len(name) <= 60
                   and name.isprintable() for project, name in value.items()):
                continue
        if key in LISTS and isinstance(value, list) and len(value) <= 500:
            if all(isinstance(v, str) and re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", v) for v in value):
                continue
        if key == "nickname" and isinstance(value, str) and len(value) <= 24 and value.isprintable():
            continue
        raise ValueError("不支持这项设置或输入不符合要求。")

    def update(data):
        current = data.setdefault("preferences", {})
        current.update(patch)
        return current

    return store.update(update)
