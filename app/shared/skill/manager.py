from __future__ import annotations

from pathlib import Path

from .base import Skill


class SkillManager:

    def __init__(
            self,
            root: str | Path = "public/skills",
    ):
        self.root = Path(root)
        self.skills: dict[str, Skill] = {}

    def load_all(self) -> dict[str, Skill]:
        self.skills = {}
        for folder in sorted(self.root.iterdir()):
            if not folder.is_dir():
                continue
            if not Path(folder, "SKILL.md").exists():
                continue
            skill = Skill.load(folder)
            if skill.name in self.skills:
                raise ValueError(f"Skill 名称重复: {skill.name}")
            self.skills[skill.name] = skill

    def get(
            self,
            name: str,
    ) -> Skill:
        name = str(name or "").strip()
        if name not in self.skills:
            name = name.replace("_", "-")
        return self.skills[name]

    def list(self) -> list[Skill]:
        return list(self.skills.values())

    def match(
            self,
            text: str,
            limit: int = 3,
    ) -> list[Skill]:
        text = str(text or "").lower()
        scored = []
        for skill in self.skills.values():
            if not skill.allow_implicit_invocation:
                continue
            score = 0
            values = [
                skill.name,
                skill.title,
                skill.description,
                *skill.keywords,
            ]
            for value in values:
                value = str(value or "").lower()
                if value and value in text:
                    score += 1
            if score:
                scored.append((score, skill))
        scored.sort(key=lambda item: item[0], reverse=True)
        return [
            skill
            for _, skill in scored[:limit]
        ]
