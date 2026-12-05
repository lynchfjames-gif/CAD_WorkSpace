"""Preview existing STEP files or in-memory CAD models in OCP CAD Viewer."""

from __future__ import annotations

import argparse
from pathlib import Path
from time import monotonic, sleep
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from cadquery import Assembly, Shape, Workplane


DEFAULT_PORT = 3939
STEP_SUFFIXES = {".step", ".stp"}


def _validate_port(port: int) -> int:
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("port must be an integer from 1 to 65535")
    return port


def preview_model(model: Assembly | Shape | Workplane, port: int = DEFAULT_PORT) -> None:
    """Display an in-memory CAD model in the local viewer."""
    _validate_port(port)

    from ocp_vscode import Camera, set_port, show, status

    set_port(port)
    before = status().get("model_seq")
    if before is None:
        raise RuntimeError(
            f"OCP CAD Viewer did not respond on 127.0.0.1:{port}. "
            "Open the viewer and check its server port."
        )

    show(model, reset_camera=Camera.RESET)
    # The viewer can reply to a status request before it finishes displaying the model.
    deadline = monotonic() + 5
    while monotonic() < deadline:
        after = status().get("model_seq")
        if after is None:
            break
        if after != before:
            return
        sleep(0.1)
    raise RuntimeError(
        f"OCP CAD Viewer on 127.0.0.1:{port} did not confirm a new scene. "
        "Check the viewer connection and model."
    )


def main(argv: list[str] | None = None) -> int:
    """Import an existing STEP file and display it in the selected viewer."""
    parser = argparse.ArgumentParser(description="Preview a STEP file in OCP CAD Viewer.")
    parser.add_argument("step_file", type=Path, help="path to a .step or .stp file")
    parser.add_argument(
        "--port", type=int, default=DEFAULT_PORT, help=f"viewer port (default: {DEFAULT_PORT})"
    )
    args = parser.parse_args(argv)

    try:
        _validate_port(args.port)
    except ValueError as error:
        parser.error(str(error))
    if not args.step_file.is_file():
        parser.error(f"STEP file does not exist or is not a regular file: {args.step_file}")
    if args.step_file.suffix.lower() not in STEP_SUFFIXES:
        parser.error(f"expected a .step or .stp file: {args.step_file}")

    try:
        from cadquery import importers

        model = importers.importStep(str(args.step_file))
    except (ImportError, OSError, RuntimeError, ValueError) as error:
        parser.exit(2, f"cad_preview: could not import {args.step_file}: {error}\n")

    try:
        preview_model(model, port=args.port)
    except (ImportError, OSError, RuntimeError, ValueError) as error:
        parser.exit(2, f"cad_preview: {error}\n")
    print(f"Displayed {args.step_file.name} in OCP CAD Viewer on port {args.port}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
