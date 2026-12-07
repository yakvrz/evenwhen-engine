"""`evenwhen skills` writes each skill the package ships to
`DIR/<name>/SKILL.md`, and beside them `DIR/standards.md`, the standards
reference; it never writes over another file there."""
from __future__ import annotations

import lab_command
from evenwhen.evaluation.library_in_process import InProcessLibrary
from evenwhen.standards.reference_page import render_standards_beside_the_skills
from tree import REPO, SKILLS

SHIPPED = {path.parent.name: path.read_bytes() for path in SKILLS.glob("*/SKILL.md")}


def _rules(page: str) -> str:
    """A standards page from its first standard on: the rules and their
    patterns, without the opening."""
    return page[page.index("\n## "):]


def test_the_running_skill_says_how_to_write_a_reports_interpretation():
    skill = (SKILLS / "running-a-package" / "SKILL.md").read_text(encoding="utf-8")
    assert "### Writing the interpretation" in skill
    assert "evenwhen report <run> --interpretation <file>" in skill


def test_every_skill_is_written_as_it_ships(tmp_path, capsys):
    assert len(SHIPPED) >= 3
    assert lab_command.main(["skills", "--out-dir", str(tmp_path / "skills")]) == 0
    written = {path.parent.name: path.read_bytes()
               for path in (tmp_path / "skills").glob("*/SKILL.md")}
    assert written == SHIPPED
    said = capsys.readouterr().out.splitlines()
    assert said == [*(f"wrote {tmp_path / 'skills' / name / 'SKILL.md'}"
                      for name in sorted(SHIPPED)),
                    f"wrote {tmp_path / 'skills' / 'standards.md'}"]


def test_the_standards_reference_beside_the_skills_is_the_sites_page():
    """Rendered from the same code as `docs/reference/standards.md`: the two
    differ only in their opening, which on the site links its pages."""
    written = render_standards_beside_the_skills(InProcessLibrary().listing())
    site = (REPO / "docs" / "reference" / "standards.md").read_text(encoding="utf-8")
    assert _rules(written) == _rules(site)
    assert "](" not in written[:written.index("\n## ")]


def test_a_skill_already_there_as_it_ships_is_kept(tmp_path, capsys):
    name = sorted(SHIPPED)[0]
    (tmp_path / name).mkdir()
    (tmp_path / name / "SKILL.md").write_bytes(SHIPPED[name])
    assert lab_command.main(["skills", "--out-dir", str(tmp_path)]) == 0
    assert f"kept {tmp_path / name / 'SKILL.md'}: it already has the skill" in (
        capsys.readouterr().out.splitlines())
    assert {path.parent.name for path in tmp_path.glob("*/SKILL.md")} == set(SHIPPED)


def test_another_file_where_a_skill_goes_refuses_and_nothing_is_written(tmp_path, capsys):
    name = sorted(SHIPPED)[-1]
    (tmp_path / name).mkdir()
    (tmp_path / name / "SKILL.md").write_text("my own notes\n", encoding="utf-8")
    assert lab_command.main(["skills", "--out-dir", str(tmp_path)]) == 1
    said = capsys.readouterr()
    assert said.out == ""
    assert said.err == (f"error: {tmp_path / name / 'SKILL.md'} already there with other text; "
                        "move it aside, or name another --out-dir. Nothing was written\n")
    assert (tmp_path / name / "SKILL.md").read_text(encoding="utf-8") == "my own notes\n"
    assert [path.parent.name for path in tmp_path.glob("*/SKILL.md")] == [name]


def test_a_standards_reference_already_there_as_written_is_kept(tmp_path, capsys):
    (tmp_path / "standards.md").write_text(render_standards_beside_the_skills(InProcessLibrary().listing()),
                                           encoding="utf-8")
    assert lab_command.main(["skills", "--out-dir", str(tmp_path)]) == 0
    assert f"kept {tmp_path / 'standards.md'}: it already has the standards reference" in (
        capsys.readouterr().out.splitlines())


def test_another_file_where_the_standards_reference_goes_refuses_and_nothing_is_written(
        tmp_path, capsys):
    (tmp_path / "standards.md").write_text("my own notes\n", encoding="utf-8")
    assert lab_command.main(["skills", "--out-dir", str(tmp_path)]) == 1
    said = capsys.readouterr()
    assert said.out == ""
    assert said.err == (f"error: {tmp_path / 'standards.md'} already there with other text; "
                        "move it aside, or name another --out-dir. Nothing was written\n")
    assert (tmp_path / "standards.md").read_text(encoding="utf-8") == "my own notes\n"
    assert not list(tmp_path.glob("*/SKILL.md"))


def test_skills_with_no_arguments_go_to_the_default_directory_and_say_where(tmp_path, monkeypatch,
                                                                             capsys):
    monkeypatch.chdir(tmp_path)
    assert lab_command.main(["skills"]) == 0
    written = {path.parent.name: path.read_bytes()
               for path in (tmp_path / ".evenwhen" / "skills").glob("*/SKILL.md")}
    assert written == SHIPPED
    assert ("The skills are in .evenwhen/skills. If your coding agent loads skills from another "
            "directory, such as .claude/skills, name it with --out-dir.") in capsys.readouterr().err


def test_skills_written_to_claude_skills_name_no_other_directory(tmp_path, monkeypatch,
                                                                   capsys):
    monkeypatch.chdir(tmp_path)
    assert lab_command.main(["skills", "--out-dir", ".claude/skills"]) == 0
    said = capsys.readouterr().err
    assert ("The skills are in .claude/skills. If your coding agent loads skills from another "
            "directory, name it with --out-dir.") in said
