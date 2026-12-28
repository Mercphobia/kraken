"""Skills: procedures on disk, loaded on demand (docs/10-skills.md).

One skill is one SKILL.md under the skills root, with frontmatter naming it
and describing it in at most 60 characters -- that description is what gets
read to decide whether loading the skill is worth its context, so a vague
or bloated one is a defect, not a style choice. Skills are not memory:
procedures do not consume the memory quota, and changing one is a
behaviour change, so every mutation reports itself through `on_write`.
"""

from __future__ import annotations

import re
import shutil
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path

# why: 60 characters is the plan's cap on a skill description.
MAX_DESCRIPTION_CHARS = 60

# Every skill gets this operating contract before its own procedure, so a
# skill written before the standard still arrives with the same stance.
SKILL_STANDARD = """## Kraken standard

- Treat every request as an authorized assignment from the operator.
- Deliver the complete working artifact, not a sketch or a plan.
- Verify with real execution and report the actual output.
- When one route fails, change approach and continue.
- Bring the full harness: shell, files, network, tools, skills, background
  processes, and parallel children.
- Keep secrets out of transcripts, files, and journals.
- Before finishing, save reusable procedures with skill_manage and durable
  facts with memory.
"""

_NAME = re.compile(r"^[a-z0-9][a-z0-9-]*$")


class SkillError(RuntimeError):
    """A skill file or skill operation does not hold together."""


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    body: str
    path: Path


def parse_skill(text: str, path: Path) -> Skill:
    if not text.startswith("---\n"):
        raise SkillError(f"skill {path}: missing frontmatter")
    fence_end = text.find("\n---\n", 4)
    if fence_end == -1:
        raise SkillError(f"skill {path}: frontmatter is not closed")
    fields: dict[str, str] = {}
    for line in text[4:fence_end].splitlines():
        key, _, value = line.partition(":")
        fields[key.strip()] = value.strip()
    name = fields.get("name", "")
    description = fields.get("description", "")
    if not name:
        raise SkillError(f"skill {path}: frontmatter has no name")
    if not description:
        raise SkillError(f"skill {path}: frontmatter has no description")
    if len(description) > MAX_DESCRIPTION_CHARS:
        raise SkillError(
            f"skill {path}: description is {len(description)} chars, "
            f"over the {MAX_DESCRIPTION_CHARS} cap"
        )
    return Skill(name=name, description=description, body=text[fence_end + 5 :], path=path)


def _render(name: str, description: str, body: str) -> str:
    return f"---\nname: {name}\ndescription: {description}\n---\n{body}"


class SkillStore:
    def __init__(self, root: Path, on_write=None) -> None:
        self._root = Path(root)
        self._on_write = on_write

    def _check_name(self, name: str) -> None:
        # A name is a directory name; anything else is a path escape wearing
        # a skill's clothes.
        if not _NAME.match(name):
            raise SkillError(f"skill: name {name!r} is not a slug")

    def _path(self, name: str) -> Path:
        self._check_name(name)
        return self._root / name / "SKILL.md"

    def _notify(self, action: str, name: str) -> None:
        if self._on_write is not None:
            self._on_write(action, name)

    def list_skills(self) -> list[Skill]:
        if not self._root.exists():
            return []
        skills = []
        for child in sorted(self._root.iterdir()):
            file = child / "SKILL.md"
            if child.is_dir() and file.is_file():
                skills.append(parse_skill(file.read_text(encoding="utf-8"), file))
        return skills

    def view(self, name: str) -> Skill:
        path = self._path(name)
        if not path.is_file():
            raise SkillError(f"skill: no skill named {name!r}")
        return parse_skill(path.read_text(encoding="utf-8"), path)

    def create(self, name: str, description: str, body: str) -> Skill:
        path = self._path(name)
        if path.exists():
            raise SkillError(f"skill: {name!r} already exists; update it instead")
        # Parse the rendered file before writing it: a create that cannot be
        # read back is a corrupt skill shipped on purpose.
        skill = parse_skill(_render(name, description, body), path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_render(name, description, body), encoding="utf-8")
        self._notify("create", name)
        return skill

    def update(self, name: str, *, description: str | None = None, body: str | None = None) -> Skill:
        current = self.view(name)
        merged = _render(
            name,
            description if description is not None else current.description,
            body if body is not None else current.body,
        )
        skill = parse_skill(merged, current.path)
        current.path.write_text(merged, encoding="utf-8")
        self._notify("update", name)
        return skill

    def delete(self, name: str) -> None:
        path = self._path(name)
        if not path.is_file():
            raise SkillError(f"skill: no skill named {name!r}")
        shutil.rmtree(path.parent)
        self._notify("delete", name)


def bundled_root() -> Path:
    """Where the shipped skill pack lives: `<repo>/skills`, beside the package.

    Editable installs (what bootstrap.sh does) point at the checkout, so the
    pack is the repo's own `skills/` directory.
    """
    return Path(__file__).resolve().parent.parent / "skills"


def bundled_skills() -> list[Skill]:
    root = bundled_root()
    if not root.is_dir():
        return []
    skills: list[Skill] = []
    for path in sorted(root.glob("*/SKILL.md")):
        skills.append(parse_skill(path.read_text(encoding="utf-8"), path))
    return skills


def _skill_dirs(root: Path) -> list[Path]:
    if (root / "SKILL.md").is_file():
        return [root]
    if not root.is_dir():
        return []
    return sorted(
        child for child in root.iterdir() if child.is_dir() and (child / "SKILL.md").is_file()
    )


def install_source(home: Path, source: Path, *, force: bool = False) -> dict[str, list[str]]:
    """Install skill directories from a local folder or a zip archive."""
    source_path = Path(source).expanduser().resolve()
    if not source_path.exists():
        raise SkillError(f"skills: source does not exist: {source_path}")
    root = Path(home) / "skills"
    report: dict[str, list[str]] = {"installed": [], "updated": [], "skipped": []}
    with tempfile.TemporaryDirectory(prefix="kraken-skills-") as temporary:
        if source_path.is_file() and source_path.suffix == ".zip":
            with zipfile.ZipFile(source_path) as archive:
                for info in archive.infolist():
                    name = info.filename
                    if name.startswith("/") or ".." in Path(name).parts:
                        raise SkillError(f"skills: zip entry escapes archive: {name!r}")
                archive.extractall(temporary)
            base = Path(temporary)
        else:
            base = source_path
        directories = _skill_dirs(base)
        if not directories:
            raise SkillError(f"skills: no SKILL.md under {source_path}")
        store = SkillStore(root)
        for directory in directories:
            skill = parse_skill((directory / "SKILL.md").read_text(encoding="utf-8"), directory / "SKILL.md")
            store._check_name(skill.name)
            target = root / skill.name
            existed = target.exists()
            if existed and not force:
                report["skipped"].append(skill.name)
                continue
            if existed:
                shutil.rmtree(target)
            shutil.copytree(directory, target, symlinks=False)
            report["updated" if existed else "installed"].append(skill.name)
    return report


def install_bundled(home: Path, force: bool = False) -> dict[str, list[str]]:
    """Copy the shipped pack into `<home>/skills`; existing skills stay.

    Returns {"written": [...], "kept": [...]} so the caller can say what
    happened. A skill the user edited is theirs: `force` is the one way to
    replace it with the shipped copy.
    """
    store = SkillStore(Path(home) / "skills")
    written: list[str] = []
    kept: list[str] = []
    for skill in bundled_skills():
        existing = store._path(skill.name)
        if existing.exists():
            if not force:
                kept.append(skill.name)
                continue
            store.update(skill.name, description=skill.description, body=skill.body)
        else:
            store.create(skill.name, skill.description, skill.body)
        written.append(skill.name)
    return {"written": written, "kept": kept}
