"""Windows-owned, append-only draft pipeline checkpoints."""

from contextlib import contextmanager
from datetime import datetime, timezone
from importlib.metadata import distributions
import ctypes
import os
from pathlib import Path
import re
import sys
from time import monotonic, sleep
from uuid import uuid4

from .config import WORKSPACE, safe_path, safe_relative, utc_value, validate_v2
from .release import GateError
from .utils import digest, file_hash, json_bytes, parse_json


SCHEMA = "pipeline_run.schema.json"
ID = re.compile(r"[0-9a-f]{32}")
RECEIPT = re.compile(r"[0-9]{8}\.json")
STAGING = re.compile(r"\.[0-9a-f]{32}\.tmp")


def run_token(value: str) -> str:
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise ValueError("invalid pipeline or artifact ID")
    return value


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def toolchain_digest() -> str:
    """Bind actual engineering code, contracts, locks and installed versions."""
    tools = WORKSPACE / "05_Tools"
    paths = [*tools.glob("*.py"), *(tools / "cad_core").glob("*.py"),
             *(tools / "schemas").glob("*.json"), *WORKSPACE.glob("requirements*lock.txt")]
    files = {path.relative_to(WORKSPACE).as_posix(): file_hash(path) for path in paths}
    packages = sorted((item.metadata["Name"], item.version) for item in distributions())
    return digest(json_bytes({"files": files, "packages": packages, "python": sys.version,
                              "interpreter": os.path.normcase(sys.executable)}))


def inventory(project_root: Path, directory: Path) -> list[dict]:
    directory = safe_path(directory)
    if not directory.is_dir() or not directory.is_relative_to(project_root):
        raise ValueError("artifact directory is outside the project")
    items = []
    seen = set()

    def collect(folder: Path) -> None:
        entries = sorted(folder.iterdir(), key=lambda path: path.name.casefold())
        if not entries:
            raise ValueError("empty artifact directory")
        for item in entries:
            rel = item.relative_to(project_root).as_posix()
            path = safe_relative(project_root, rel)
            if rel.casefold() in seen:
                raise ValueError("case-colliding artifact path")
            seen.add(rel.casefold())
            if path.is_dir():
                collect(path)
            elif path.is_file():
                data = path.read_bytes()
                items.append({"path": rel, "bytes": len(data), "sha256": digest(data)})
            else:
                raise ValueError("unexpected artifact entry")

    collect(directory)
    return sorted(items, key=lambda item: item["path"])


@contextmanager
def exclusive_owner(path: Path):
    """Hold a non-inheritable Windows handle with sharing disabled."""
    if os.name != "nt":
        raise OSError("pipeline checkpoints require Windows exclusive file ownership")
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create_file = kernel.CreateFileW
    create_file.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                            wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    create_file.restype = wintypes.HANDLE
    close_handle = kernel.CloseHandle
    close_handle.argtypes = (wintypes.HANDLE,)
    close_handle.restype = wintypes.BOOL
    generic_read = 0x80000000
    open_always = 4
    open_reparse_point = 0x00200000
    invalid_handle = ctypes.c_void_p(-1).value
    deadline = monotonic() + 2.0
    while True:
        handle = create_file(str(safe_path(path)), generic_read, 0, None,
                             open_always, open_reparse_point, None)
        if handle != invalid_handle:
            break
        error = ctypes.get_last_error()
        if error not in (32, 33):
            raise ctypes.WinError(error)
        # Windows can briefly retain sharing state after the old process exits.
        # Every attempt still requires the same exclusive, non-inheritable handle.
        if monotonic() >= deadline:
            raise GateError("pipeline run already has a Windows owner", 2)
        sleep(0.05)
    try:
        if not safe_path(path).is_file():
            raise ValueError("pipeline lock is not an ordinary file")
        yield
    finally:
        close_handle(handle)


def stage_bytes(destination: Path, data: bytes) -> Path:
    staging = safe_relative(destination.parent, f".{uuid4().hex}.tmp")
    with staging.open("xb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    return staging


def publish(destination: Path, data: bytes) -> None:
    if os.name != "nt":
        raise OSError("pipeline receipts require Windows no-replace rename")
    staging = stage_bytes(destination, data)
    try:
        staging.rename(destination)
    finally:
        staging.unlink(missing_ok=True)


class Journal:
    """A verified receipt chain for one owned run directory."""

    def __init__(self, root: Path, identity: dict, fresh: bool):
        self.root = root
        self.attempt_id = uuid4().hex
        self.completed: list[dict] = []
        self.active: dict | None = None
        self.sequence = 0
        self.ended_attempts: set[str] = set()
        self.last_attempt: str | None = None
        header = safe_relative(root, "run.json")
        if fresh:
            created = identity | {"created_at": now()}
            validate_v2(SCHEMA, created, "header")
            publish(header, json_bytes(created))
        raw = header.read_bytes()
        self.header = parse_json(raw)
        validate_v2(SCHEMA, self.header, "header")
        if {k: v for k, v in self.header.items() if k != "created_at"} != identity:
            raise ValueError("stale pipeline project, approved inputs, toolchain or stage plan")
        self.timestamp = utc_value(self.header["created_at"])
        if self.timestamp > datetime.now(timezone.utc):
            raise ValueError("pipeline header timestamp is in the future")
        self.prior = digest(raw)
        receipts = []
        for member in root.iterdir():
            name = member.name
            if not RECEIPT.fullmatch(name) and name not in {"run.json", "owner.lock"} and not STAGING.fullmatch(name):
                raise ValueError("unexpected pipeline state file")
            if not safe_relative(root, name).is_file():
                raise ValueError("non-file pipeline state member")
            if RECEIPT.fullmatch(name):
                receipts.append(member)
        for member in sorted(receipts):
            if member.name != self._next_name():
                raise ValueError("missing or unordered pipeline receipt")
            self._apply(member.read_bytes())

    def _next_name(self) -> str:
        return f"{self.sequence + 1:08d}.json"

    def _apply(self, raw: bytes) -> None:
        event = parse_json(raw)
        validate_v2(SCHEMA, event, "receipt")
        expected = self.header["stages"]
        timestamp = utc_value(event["at"])
        if (len(self.completed) >= len(expected) or event["stage"] != expected[len(self.completed)]
                or event["run_id"] != self.header["run_id"] or event["sequence"] != self.sequence + 1
                or event["prior_sha256"] != self.prior
                or not self.timestamp <= timestamp <= datetime.now(timezone.utc)):
            raise ValueError("invalid pipeline receipt chain or stage order")
        transition, attempt = event["transition"], event["attempt_id"]
        if transition == "PASS":
            if event["code"] or not event["output_id"] or not event["files"]:
                raise ValueError("passing stage lacks verified outputs")
            names = [item["path"] for item in event["files"]]
            if len({name.casefold() for name in names}) != len(names):
                raise ValueError("case-colliding checkpoint artifacts")
            for name in names:
                safe_relative(Path(self.header["project_root"]), name)
        elif event["output_id"] or event["files"] or bool(event["code"]) != (transition == "FAIL"):
            raise ValueError("invalid non-passing stage payload")
        if transition == "STARTED":
            if self.active or attempt in self.ended_attempts:
                raise ValueError("invalid stage start")
            if self.last_attempt is not None and self.last_attempt != attempt:
                self.ended_attempts.add(self.last_attempt)
            self.last_attempt = attempt
            self.active = event
        else:
            if not self.active or self.active["attempt_id"] != attempt:
                raise ValueError("stage completion has no matching start")
            if transition == "PASS":
                self.completed.append(event)
            else:
                self.ended_attempts.add(attempt)
            self.active = None
        self.prior = digest(raw)
        self.timestamp = timestamp
        self.sequence += 1

    def record(self, stage: str, transition: str, *, output_id="", files=None, code=0,
               detail="", attempt_id=None) -> None:
        event = {"version": 1, "run_id": self.header["run_id"], "attempt_id": attempt_id or self.attempt_id,
                 "sequence": self.sequence + 1, "prior_sha256": self.prior, "stage": stage,
                 "transition": transition, "at": now(), "output_id": output_id,
                 "files": files if files is not None else [], "code": code, "detail": detail}
        path = safe_relative(self.root, self._next_name())
        raw = json_bytes(event)
        self._apply(raw)
        publish(path, raw)

    def interrupt(self) -> None:
        if self.active:
            self.record(self.active["stage"], "INTERRUPTED", attempt_id=self.active["attempt_id"],
                        detail="Prior owner exited without publishing a completion receipt")

    def handoff(self, verified_count: int, outcome: str, code: int, stage: str, detail: str = "") -> dict:
        verified = self.completed[:verified_count]
        result = {"version": 1, "run_id": self.header["run_id"], "attempt_id": self.attempt_id,
                  "project_id": self.header["project_id"], "revision": self.header["revision"],
                  "completed_stages": [event["stage"] for event in verified],
                  "evidence": [item for event in verified for item in event["files"]],
                  "outcome": outcome, "exit_code": code, "stage": stage, "detail": detail,
                  "limitations": ["Draft evidence only. Local state is not proof of authorship."],
                  "next_decision": ("Review the verified draft evidence" if not code
                                    else "Resolve the blocker before explicitly requesting resume")}
        validate_v2(SCHEMA, result, "handoff")
        return result


@contextmanager
def open_run(project_root: Path, run_id: str, identity: dict, *, fresh: bool):
    root = safe_relative(project_root, f"revisions/pipeline-runs/{run_token(run_id)}")
    if fresh:
        root.mkdir(parents=True, exist_ok=False)
    elif not root.is_dir() or not safe_relative(root, "run.json").is_file():
        raise ValueError("pipeline run does not have a committed header")
    with exclusive_owner(safe_relative(root, "owner.lock")):
        yield Journal(root, identity, fresh)
