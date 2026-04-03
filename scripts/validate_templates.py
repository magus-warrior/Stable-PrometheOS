"""Utility to compile all Jinja2 templates and surface syntax errors early."""

from __future__ import annotations

import argparse
import os
import sys
from typing import Iterable, List

from jinja2 import Environment, FileSystemLoader, TemplateSyntaxError


def iter_templates(root: str) -> Iterable[str]:
    for dirpath, _, filenames in os.walk(root):
        for filename in filenames:
            if filename.endswith(('.html', '.jinja', '.j2')):
                yield os.path.relpath(os.path.join(dirpath, filename), root)


def validate_templates(root: str) -> List[str]:
    env = Environment(loader=FileSystemLoader(root))
    errors: List[str] = []
    for template in iter_templates(root):
        try:
            env.get_template(template)
        except TemplateSyntaxError as exc:
            errors.append(f"{template}: {exc.message} (line {exc.lineno})")
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "root",
        nargs="?",
        default="templates",
        help="Path to the directory containing Jinja templates (default: templates)",
    )
    args = parser.parse_args(argv)
    root = os.path.abspath(args.root)

    if not os.path.isdir(root):
        print(f"Template root '{root}' does not exist", file=sys.stderr)
        return 2

    errors = validate_templates(root)
    if errors:
        print("Found template syntax errors:")
        for error in errors:
            print(f" - {error}")
        return 1

    print(f"All templates in '{root}' compiled successfully.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
