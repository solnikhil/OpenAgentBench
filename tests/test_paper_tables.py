import importlib.util
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAPER = ROOT / "paper"


def load_script():
    spec = importlib.util.spec_from_file_location("make_tables", PAPER / "scripts" / "make_tables.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def strip_comments(text):
    return re.sub(r"(?<!\\)%.*", "", text)


def manuscript():
    files = [PAPER / "main.tex"] + sorted((PAPER / "sections").glob("*.tex"))
    return {path.name: strip_comments(path.read_text(encoding="utf-8")) for path in files}


class PaperTablesTest(unittest.TestCase):
    def test_generated_files_match_repository_sources(self):
        self.assertEqual(load_script().main(["--check"]), 0)

    def test_numeric_macros_used_in_prose_are_generated(self):
        numbers = (PAPER / "generated" / "numbers.tex").read_text(encoding="utf-8")
        generated = set(re.findall(r"\\newcommand\{\\([A-Za-z]+)\}", numbers))
        prefixes = ("Num", "Cohort", "Hr", "Panel", "Audit", "Ling", "Terra", "Slack", "Heldout", "Auth",
                    "Admission", "Rerun")
        for name, text in manuscript().items():
            for macro in set(re.findall(r"\\([A-Z][A-Za-z]+)", text)):
                if macro.startswith(prefixes):
                    self.assertIn(macro, generated, f"{name}: \\{macro} is not in generated/numbers.tex")

    def test_citations_labels_and_inputs_resolve(self):
        texts = manuscript()
        body = "\n".join(texts.values())
        keys = set(re.findall(r"@\w+\{([^,\s]+),", (PAPER / "references.bib").read_text(encoding="utf-8")))
        cited = {key.strip() for group in re.findall(r"\\cite[a-z]*\{([^}]+)\}", body) for key in group.split(",")}
        self.assertFalse(cited - keys, f"undefined citation keys: {sorted(cited - keys)}")
        labels = re.findall(r"\\label\{([^}]+)\}", body)
        self.assertEqual(len(labels), len(set(labels)), "duplicate labels")
        self.assertFalse(set(re.findall(r"\\ref\{([^}]+)\}", body)) - set(labels))
        for target in re.findall(r"\\(?:input|widetable)\{([^}#]+)\}", body):
            self.assertTrue((PAPER / (target + ".tex")).exists(), f"missing input {target}")

    def test_braces_and_environments_balance(self):
        for name, text in manuscript().items():
            plain = re.sub(r"\\[{}]", "", text)
            self.assertEqual(plain.count("{"), plain.count("}"), f"{name}: unbalanced braces")
            opened = re.findall(r"\\begin\{(\w+\*?)\}", text)
            closed = re.findall(r"\\end\{(\w+\*?)\}", text)
            self.assertEqual(sorted(opened), sorted(closed), f"{name}: unbalanced environments")

    def test_no_sentence_is_repeated(self):
        for name, text in manuscript().items():
            seen = set()
            for sentence in re.split(r"(?<=[.}])\s+", text):
                key = " ".join(sentence.split())
                if len(key) > 60:
                    self.assertNotIn(key, seen, f"{name}: repeated sentence: {key[:80]}")
                    seen.add(key)

    def test_bibliography_prints_no_todo(self):
        notes = re.findall(r"note\s*=\s*\{([^}]*)\}", (PAPER / "references.bib").read_text(encoding="utf-8"))
        self.assertFalse([note for note in notes if "TODO" in note])


if __name__ == "__main__":
    unittest.main()
