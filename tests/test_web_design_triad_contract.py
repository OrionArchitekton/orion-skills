"""Contract tests for the 9-stage web design triad and public hygiene.

Each rule is asserted inside the section or list item that must carry it, so a
rule that moves to the wrong stage, or is removed while a stray keyword stays
elsewhere in the document, fails the contract.
"""

from __future__ import annotations

import importlib.util
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
BAD_DASH_RE = re.compile(r"[\u2013\u2014\u2015]")
TRIAD_SKILLS = ("orion-web-director", "orion-frontend-builder", "web-render-reviewer")


def _load_redactor():
    path = ROOT / "skills/gist/publish-core/redactor.py"
    spec = importlib.util.spec_from_file_location("orion_skills_redactor", path)
    module = importlib.util.module_from_spec(spec)
    assert spec is not None and spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def _section(md: str, heading: str) -> str:
    """Return the body of a `## heading` section, up to the next `## ` heading."""
    match = re.search(
        rf"^## {re.escape(heading)}[ \t]*\n(.*?)(?=^## |\Z)", md, re.MULTILINE | re.DOTALL
    )
    assert match is not None, f"Missing section: ## {heading}"
    return match.group(1)


def _numbered_item(md: str, number: int, title: str) -> str:
    """Return the single-line body of a `N. **Title:** ...` list item."""
    match = re.search(
        rf"^{number}\. \*\*{re.escape(title)}:\*\*(.*)$", md, re.MULTILINE
    )
    assert match is not None, f"Missing list item: {number}. **{title}:**"
    return match.group(1)


def _bold_bullet(md: str, label: str) -> str:
    """Return the single-line body of a `- **Label:** ...` bullet."""
    match = re.search(rf"^- \*\*{re.escape(label)}:\*\*(.*)$", md, re.MULTILINE)
    assert match is not None, f"Missing bullet: - **{label}:**"
    return match.group(1)


def _warning_block(md: str) -> str:
    match = re.search(r"^- \*\*WARNING:\*\*\n(.*?)(?=^- \*\*INFO:\*\*)", md, re.MULTILINE | re.DOTALL)
    assert match is not None, "Missing WARNING block in severity rubric"
    return match.group(1)


class WebDesignTriadContractTest(unittest.TestCase):
    def test_director_stage2_has_precode_genericness_check_and_pointer(self):
        director_md = _read("skills/orion-web-director/SKILL.md")
        lifecycle = _section(director_md, "The 9-Stage Studio Lifecycle")
        stage2 = _numbered_item(lifecycle, 2, "Creative Direction")
        self.assertRegex(stage2, r"(?i)pre-code genericness self-check")
        self.assertRegex(stage2, r"(?i)would not fit an unrelated industry brief")
        discovery = _numbered_item(lifecycle, 1, "Discovery")
        self.assertNotRegex(discovery, r"(?i)genericness")

        depth = _section(director_md, "Reference Depth")
        self.assertIn("references/archetypes-and-tokens.md", depth)
        self.assertRegex(depth, r"(?i)during Stages 2 and 3")
        self.assertRegex(depth, r"(?i)ai-slop calibration rules")
        self.assertRegex(depth, r"(?i)ux microcopy discipline")

    def test_director_reference_depth_covers_calibration_rules_within_budget(self):
        ref_path = ROOT / "skills/orion-web-director/references/archetypes-and-tokens.md"
        lines = ref_path.read_text(encoding="utf-8").splitlines()
        text = "\n".join(lines)
        self.assertLessEqual(len(lines), 95, f"Expected <=95 lines, got {len(lines)}")
        self.assertFalse(BAD_DASH_RE.search(text), "Found banned long dash in archetypes-and-tokens.md")

        calibration = _section(text, "AI-Slop Calibration and UX Microcopy")
        self.assertRegex(calibration, r"(?i)reject default ai clusters unless the brief explicitly requests them")
        # The director records briefed exceptions where the Stage 6 reviewer reads them.
        self.assertRegex(calibration, r"(?i)record each explicitly requested cluster in `DESIGN\.md`")

        # 1. Explicit AI-slop default clusters
        palette = _bold_bullet(calibration, "Default palette and chrome tells")
        self.assertRegex(palette, r"^\s*Reject\b")
        for token in ("#F4F1EA", "#D97757", "#C45C26"):
            self.assertIn(token, palette)
        self.assertRegex(palette, r"(?i)middle-dot metadata chains")
        self.assertRegex(palette, r"(?i)tracked uppercase eyebrow")
        self.assertRegex(palette, r"(?i)trailing arrows \(`->`\)")

        # 2. True-sequence numbering rule
        numbering = _bold_bullet(calibration, "True-sequence numbering")
        self.assertRegex(numbering, r"01\s*/\s*02\s*/\s*03")
        self.assertRegex(numbering, r"(?i)strictly for chronological steps or ordered pipelines")
        self.assertRegex(numbering, r"(?i)unordered feature and problem blocks unnumbered")

        # 3. Unified h1 voice
        h1 = _bold_bullet(calibration, "Unified `<h1>` voice")
        self.assertRegex(h1, r"(?i)one cohesive typographic statement")
        self.assertRegex(h1, r"(?i)rather than italicizing or recoloring a single emphasis word")

        # 4. Verb-consistent UX microcopy
        microcopy = _bold_bullet(calibration, "Verb-consistent microcopy")
        self.assertRegex(microcopy, r"`Publish` produces `Published`")
        self.assertRegex(microcopy, r"`Save changes` over `Submit`")
        self.assertRegex(microcopy, r"(?i)non-apologetic")

    def test_frontend_builder_covers_react19_compiler_and_tsc_check(self):
        skill_text = _read("skills/orion-frontend-builder/SKILL.md")
        ref_text = _read("skills/orion-frontend-builder/references/primitives-and-assets.md")
        ref_lines = ref_text.splitlines()
        self.assertLessEqual(len(ref_lines), 95, f"Expected <=95 lines, got {len(ref_lines)}")
        self.assertFalse(BAD_DASH_RE.search(skill_text + ref_text), "Found banned long dash in orion-frontend-builder")

        build = _section(skill_text, "Build Contract")
        item7 = _numbered_item(build, 7, "Reduced Motion, Compiler & Freeze Safety")
        self.assertRegex(item7, r"Under React 19 Compiler, omit manual `useMemo`/`useCallback` micro-optimizations")
        self.assertRegex(item7, r"(?i)unless profiling proves an escape hatch is required")
        # Typecheck applies to TypeScript projects; JavaScript-only projects get a declared alternative.
        self.assertRegex(item7, r"`tsc --noEmit`[^.]*when the project has a `tsconfig\.json`")
        self.assertRegex(item7, r"(?i)JavaScript-only projects[^.]*declared lint and build")
        # A references-only root tsconfig must not let edited sources skip the typecheck.
        self.assertRegex(item7, r"(?i)project `references`[^.]*`tsc -b`[^.]*`tsc --noEmit -p")
        # A root config with its own files plus references must also use the reference-aware check.
        self.assertRegex(item7, r"(?i)also lists its own files")
        self.assertNotRegex(item7, r"(?i)only lists project `references`")

        checks = _section(ref_text, "Pre-Capture Unit Checks")
        first = re.search(r"^1\. (.*)$", checks, re.MULTILINE)
        self.assertIsNotNone(first)
        self.assertRegex(first.group(1), r"`tsc --noEmit`[^.]*`tsconfig\.json`")
        self.assertRegex(first.group(1), r"(?i)JavaScript-only projects[^.]*declared lint and build")
        self.assertRegex(first.group(1), r"(?i)project `references`[^.]*`tsc -b`[^.]*`tsc --noEmit -p")
        self.assertRegex(first.group(1), r"(?i)also lists its own files")
        self.assertNotRegex(first.group(1), r"(?i)only lists project `references`")
        self.assertRegex(first.group(1), r"React 19 Compiler code omitting manual `useMemo`/`useCallback`")

    def test_reviewer_warning_rubric_covers_calibration_tells_and_honors_brief(self):
        reviewer = _read("skills/web-render-reviewer/SKILL.md")
        # The explicit brief request must reach the reviewer through a named, authoritative input.
        inputs = _section(reviewer, "Required Bundle Inputs")
        self.assertRegex(inputs, r"(?i)`DESIGN\.md`[^\n]*authoritative record of explicitly briefed")
        # DESIGN.md is optional: its absence must never block an otherwise complete render review.
        design_line = re.search(r"^- `DESIGN\.md`(.*)$", inputs, re.MULTILINE)
        self.assertIsNotNone(design_line, "DESIGN.md input bullet missing")
        self.assertRegex(design_line.group(1), r"(?i)optional, never required evidence")
        self.assertRegex(design_line.group(1), r"(?i)when absent, review against the named reference")
        self.assertRegex(design_line.group(1), r"`no DESIGN\.md` as `INFO`")
        self.assertRegex(design_line.group(1), r"(?i)never `VERDICT: FIX FIRST`")
        rubric = _section(reviewer, "Severity Rubric")
        info = re.search(r"^- \*\*INFO:\*\*\n(.*)\Z", rubric, re.MULTILINE | re.DOTALL)
        self.assertIsNotNone(info)
        self.assertIn("`no DESIGN.md`", info.group(1))
        contract = _section(reviewer, "Output Contract (under 450 words)")
        verdict_line = re.search(r"^- Line 1:(.*)$", contract, re.MULTILINE)
        self.assertIsNotNone(verdict_line)
        self.assertRegex(verdict_line.group(1), r"`DESIGN\.md` is optional and never required evidence")
        warning = _warning_block(rubric)
        tells = re.search(r"^  - Any of the multi-source AI-design tells(.*)$", warning, re.MULTILINE)
        self.assertIsNotNone(tells, "AI-design tells bullet missing from WARNING block")
        tells_line = tells.group(1)
        # Original five tells stay unconditional.
        for tell in (
            "purple/violet gradients",
            "Inter/default sans everywhere",
            "rows of 3 identical cards",
            "tracked-caps eyebrow labels above headings",
        ):
            self.assertIn(tell, tells_line)
        self.assertRegex(tells_line, r"single accented, italicized, or recolored word in headline")
        # Reference-derived clusters are exempt only when the brief explicitly requests them.
        briefed = re.search(r"unless `DESIGN\.md` records an explicit brief request for them,(.*)$", tells_line)
        self.assertIsNotNone(briefed, "Brief exemption clause missing from AI-design tells")
        exempt = briefed.group(1)
        for token in ("#F4F1EA", "#D97757", "#C45C26"):
            self.assertIn(token, exempt)
        self.assertRegex(exempt, r"(?i)middle-dot metadata chains")
        self.assertRegex(exempt, r"(?i)trailing arrows \(`->`\)")
        self.assertRegex(exempt, r"`01 / 02 / 03` markers on non-sequential content")

        microcopy = re.search(r"^  - Microcopy drift(.*)$", warning, re.MULTILINE)
        self.assertIsNotNone(microcopy, "Microcopy drift bullet missing from WARNING block")
        self.assertRegex(microcopy.group(1), r"(?i)button and toast verbs")
        self.assertRegex(microcopy.group(1), r"(?i)apologetic")

    def test_triad_skills_pass_public_redactor_and_have_no_long_dashes(self):
        with tempfile.TemporaryDirectory() as td:
            rules = Path(td) / "rules.txt"
            rules.write_text("", encoding="utf-8")
            with patch.dict(os.environ, {"HOME": td, "X_DENYLIST_FILE": str(rules)}, clear=True):
                redactor = _load_redactor()
                for skill in TRIAD_SKILLS:
                    for md_file in sorted((ROOT / "skills" / skill).rglob("*.md")):
                        with self.subTest(file=str(md_file.relative_to(ROOT))):
                            txt = md_file.read_text(encoding="utf-8")
                            self.assertFalse(BAD_DASH_RE.search(txt), f"Long dash in {md_file}")
                            verdict, hits = redactor.decision(txt)
                            self.assertEqual(verdict, "PUBLISH", f"Redactor hits in {md_file}: {hits}")
                            self.assertEqual(hits, [])


if __name__ == "__main__":
    unittest.main()
