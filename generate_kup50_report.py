#!/usr/bin/env python3
"""Generuj raport KUP50 oraz pliki zmian dla lokalnych repozytoriów DAB-SDR."""

from __future__ import annotations

import argparse
import calendar
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Sequence
from urllib.parse import urlsplit


CODE_DIRECTORY = Path("code")
SECRETS_CONFIG_NAME = ".kup50-secrets.json"

MONTH_NAMES = (
    "",
    "styczeń",
    "luty",
    "marzec",
    "kwiecień",
    "maj",
    "czerwiec",
    "lipiec",
    "sierpień",
    "wrzesień",
    "październik",
    "listopad",
    "grudzień",
)

RECORD_SEPARATOR = "\x1e"
FIELD_SEPARATOR = "\x1f"
MERGE_SOURCE_PATTERN = re.compile(
    r"\bfrom\s+(?P<branch>\S+)\s+into\s+(?P<target>\S+)\s*$",
    re.IGNORECASE,
)


class Kup50Error(RuntimeError):
    """Błąd, który można bezpiecznie pokazać użytkownikowi."""


@dataclass(frozen=True)
class Remote:
    name: str
    url: str
    clean_url: str


@dataclass(frozen=True)
class Identity:
    name: str
    email: str


@dataclass(frozen=True)
class Commit:
    sha: str
    short_sha: str
    parents: tuple[str, ...]
    author_name: str
    author_email: str
    authored_at: datetime
    committed_at: datetime
    subject: str
    log_order: int
    branches: tuple[str, ...]
    merged_to_integration: bool
    patch_id: str


@dataclass(frozen=True)
class Baseline:
    repository: str
    branch: str
    commit: str | None


@dataclass(frozen=True)
class RepositoryAnalysis:
    name: str
    path: Path
    identity: Identity
    remotes: tuple[Remote, ...]
    gitea_url: str
    gitea_inferred: bool
    gerrit_url: str
    gerrit_inferred: bool
    integration_ref: str
    commits: tuple[Commit, ...]
    baselines: tuple[Baseline, ...]

    @property
    def integration_branch(self) -> str:
        return self.integration_ref.rsplit("/", 1)[-1]


def git(
    repository: Path,
    arguments: Sequence[str],
    *,
    check: bool = True,
    input_data: bytes | None = None,
) -> subprocess.CompletedProcess[bytes]:
    environment = os.environ.copy()
    environment.update(
        {
            "GIT_TERMINAL_PROMPT": "0",
            "LC_ALL": "C.UTF-8",
        }
    )
    result = subprocess.run(
        ["git", "-C", str(repository), *arguments],
        input=input_data,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=environment,
        check=False,
    )
    if check and result.returncode != 0:
        message = result.stderr.decode("utf-8", errors="replace").strip()
        command = " ".join(arguments)
        raise Kup50Error(f"Polecenie git {command!r} zakończyło się błędem: {message}")
    return result


def git_text(repository: Path, arguments: Sequence[str]) -> str:
    return git(repository, arguments).stdout.decode("utf-8", errors="replace").strip()


def config_value(repository: Path, key: str) -> str:
    result = git(repository, ["config", "--get", key], check=False)
    if result.returncode != 0:
        return ""
    return result.stdout.decode("utf-8", errors="replace").strip()


def clean_remote_url(url: str) -> str:
    if "://" in url:
        parsed = urlsplit(url)
        authority = parsed.netloc
        if "@" in authority:
            user_info, host = authority.rsplit("@", 1)
            if parsed.scheme.lower() in {"ssh", "git"}:
                username = user_info.split(":", 1)[0]
                authority = f"{username}@{host}" if username else host
            else:
                authority = host
        path = parsed.path
        if "gerrit" in authority.casefold() and path.startswith("/a/"):
            path = path[2:]
        return f"{parsed.scheme.lower()}://{authority}{path}"

    scp_match = re.match(
        r"^(?:(?P<user>[^@/]+)@)?(?P<host>[^:]+):(?P<path>.+)$",
        url,
    )
    if scp_match:
        user = f"{scp_match.group('user')}@" if scp_match.group("user") else ""
        return (
            f"ssh://{user}{scp_match.group('host')}/"
            f"{scp_match.group('path').lstrip('/')}"
        )

    return url


def load_blocked_values(config_path: Path | None = None) -> tuple[str, ...]:
    path = config_path or Path(__file__).resolve().parent / SECRETS_CONFIG_NAME
    try:
        raw_config = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ()
    except (OSError, UnicodeError) as error:
        raise Kup50Error(
            "Nie można odczytać konfiguracji listy blokowanych wartości."
        ) from error

    try:
        config = json.loads(raw_config)
    except (json.JSONDecodeError, UnicodeError) as error:
        raise Kup50Error(
            "Nieprawidłowa konfiguracja listy blokowanych wartości (błędny JSON)."
        ) from error

    if (
        not isinstance(config, dict)
        or set(config) != {"blocked_values"}
        or not isinstance(config["blocked_values"], list)
        or any(not isinstance(value, str) or not value for value in config["blocked_values"])
    ):
        raise Kup50Error(
            "Nieprawidłowa konfiguracja: wymagane jest pole blocked_values "
            "z tablicą niepustych tekstów."
        )
    return tuple(config["blocked_values"])


def read_remotes(repository: Path) -> tuple[Remote, ...]:
    output = git_text(repository, ["remote", "-v"])
    remotes: list[Remote] = []
    seen: set[tuple[str, str]] = set()
    for line in output.splitlines():
        match = re.match(r"^(\S+)\s+(\S+)\s+\((fetch|push)\)$", line)
        if not match or match.group(3) != "fetch":
            continue
        name, url = match.group(1), match.group(2)
        key = (name, url)
        if key in seen:
            continue
        seen.add(key)
        remotes.append(Remote(name=name, url=url, clean_url=clean_remote_url(url)))
    return tuple(remotes)


def is_git_repository(path: Path) -> bool:
    marker = path / ".git"
    return marker.is_dir() or marker.is_file()


def declared_submodule_paths(repository: Path) -> tuple[Path, ...]:
    gitmodules = repository / ".gitmodules"
    if not gitmodules.is_file():
        return ()

    result = git(
        repository,
        [
            "config",
            "--file",
            str(gitmodules),
            "--get-regexp",
            r"^submodule\..*\.path$",
        ],
        check=False,
    )
    if result.returncode == 1:
        return ()
    if result.returncode != 0:
        message = result.stderr.decode("utf-8", errors="replace").strip()
        raise Kup50Error(
            f"Nie udało się odczytać submodułów z {gitmodules}: {message}"
        )

    paths: list[Path] = []
    for line in result.stdout.decode("utf-8", errors="replace").splitlines():
        fields = line.split(maxsplit=1)
        if len(fields) != 2:
            raise Kup50Error(f"Nieprawidłowa ścieżka submodułu w {gitmodules}")
        submodule_path = Path(fields[1])
        if submodule_path.is_absolute() or ".." in submodule_path.parts:
            raise Kup50Error(
                f"Niedozwolona ścieżka submodułu {submodule_path} w {gitmodules}"
            )
        paths.append(submodule_path)
    return tuple(paths)


def discover_repository_paths(code_directory: Path) -> tuple[Path, ...]:
    if not code_directory.is_dir():
        raise Kup50Error(f"Brak katalogu z repozytoriami: {code_directory}")

    discovered: list[Path] = []
    repository_roots: set[Path] = set()
    visited_directories: set[tuple[int, int]] = set()

    def register_repository(repository: Path) -> None:
        top_level = Path(
            git_text(repository, ["rev-parse", "--show-toplevel"])
        ).resolve()
        if top_level not in repository_roots:
            repository_roots.add(top_level)
            discovered.append(repository)

        for relative_path in declared_submodule_paths(repository):
            submodule = repository / relative_path
            if not submodule.is_dir() or not is_git_repository(submodule):
                continue
            register_repository(submodule)

    def visit(directory: Path) -> None:
        try:
            stat_result = directory.stat()
        except OSError as error:
            raise Kup50Error(
                f"Nie można odczytać katalogu repozytoriów {directory}: {error}"
            ) from error

        identity = (stat_result.st_dev, stat_result.st_ino)
        if identity in visited_directories:
            return
        visited_directories.add(identity)

        if is_git_repository(directory):
            register_repository(directory)
            return

        try:
            entries = sorted(directory.iterdir(), key=lambda entry: entry.name)
        except OSError as error:
            raise Kup50Error(f"Nie można odczytać katalogu {directory}: {error}") from error

        for entry in entries:
            if entry.name == ".git":
                continue
            if entry.is_symlink() and not entry.exists():
                raise Kup50Error(f"Uszkodzone dowiązanie symboliczne: {entry}")
            if entry.is_dir():
                visit(entry)

    visit(code_directory)
    if not discovered:
        raise Kup50Error(f"Nie znaleziono repozytoriów Git w katalogu {code_directory}")
    return tuple(discovered)


def remote_is_gerrit(remote: Remote) -> bool:
    value = f"{remote.name} {remote.clean_url}".lower()
    return "gerrit" in value


def remote_is_gitea(remote: Remote) -> bool:
    return (
        "gitea" in remote.name.lower()
        or "gitea" in remote.clean_url.lower()
        or remote.name.lower() == "origin"
    ) and not remote_is_gerrit(remote)


def infer_gerrit_base(all_remotes: Sequence[Remote]) -> str | None:
    for remote in all_remotes:
        if not remote_is_gerrit(remote):
            continue
        if "/" in remote.clean_url.rstrip("/"):
            return remote.clean_url.rstrip("/").rsplit("/", 1)[0] + "/"
    return None


def infer_gitea_url(repository_name: str, all_remotes: Sequence[Remote]) -> str | None:
    for remote in all_remotes:
        if not remote_is_gitea(remote) or "/" not in remote.clean_url:
            continue
        prefix = remote.clean_url.rsplit("/", 1)[0] + "/"
        suffix = ".git" if remote.clean_url.endswith(".git") else ""
        return f"{prefix}{repository_name}{suffix}"
    return None


def repository_identity(repository: Path) -> Identity:
    name = config_value(repository, "user.name")
    email = config_value(repository, "user.email")
    if not name and not email:
        raise Kup50Error(
            f"Nie znaleziono user.name/user.email dla repozytorium {repository}"
        )
    return Identity(name=name, email=email)


def branch_references(repository: Path) -> tuple[str, ...]:
    output = git_text(
        repository,
        [
            "for-each-ref",
            "--format=%(refname)",
            "refs/heads",
            "refs/remotes",
        ],
    )
    return tuple(
        ref
        for ref in output.splitlines()
        if ref and not ref.endswith("/HEAD") and "/refs/" not in ref
    )


def select_integration_ref(repository: Path, remotes: Sequence[Remote]) -> str:
    refs = set(branch_references(repository))
    preferred_remotes = [
        remote.name
        for remote in remotes
        if remote_is_gitea(remote) and remote.name.lower() != "gitea-local"
    ]
    preferred_remotes.extend(remote.name for remote in remotes if remote.name == "origin")
    preferred_remotes.extend(remote.name for remote in remotes)

    seen: set[str] = set()
    ordered_remotes: list[str] = []
    for remote_name in preferred_remotes:
        if remote_name not in seen:
            seen.add(remote_name)
            ordered_remotes.append(remote_name)

    for branch in ("develop", "main", "master"):
        for remote_name in ordered_remotes:
            candidate = f"refs/remotes/{remote_name}/{branch}"
            if candidate in refs:
                return candidate

        candidate = f"refs/heads/{branch}"
        if candidate in refs:
            return candidate

    raise Kup50Error(
        "Nie znaleziono żadnej z gałęzi develop, main ani master "
        f"w repozytorium {repository}"
    )


def parse_commit_log(repository: Path, references: Sequence[str], year: int, month: int) -> list[Commit]:
    _, last_day = calendar.monthrange(year, month)
    since = f"{year:04d}-{month:02d}-01T00:00:00"
    until = f"{year:04d}-{month:02d}-{last_day:02d}T23:59:59"
    log_format = (
        f"%H{FIELD_SEPARATOR}%h{FIELD_SEPARATOR}%P{FIELD_SEPARATOR}"
        f"%an{FIELD_SEPARATOR}%ae{FIELD_SEPARATOR}%aI{FIELD_SEPARATOR}"
        f"%cI{FIELD_SEPARATOR}"
        f"%s{RECORD_SEPARATOR}"
    )
    output = git(
        repository,
        [
            "log",
            "--no-color",
            "--date-order",
            "--abbrev=8",
            f"--since={since}",
            f"--until={until}",
            f"--format={log_format}",
            *references,
        ],
    ).stdout.decode("utf-8", errors="replace")

    commits: list[Commit] = []
    for log_order, raw_record in enumerate(output.split(RECORD_SEPARATOR)):
        record = raw_record.strip("\n")
        if not record:
            continue
        fields = record.split(FIELD_SEPARATOR)
        if len(fields) != 8:
            raise Kup50Error(
                f"Nie udało się odczytać rekordu historii Git w {repository}"
            )
        (
            sha,
            short_sha,
            parent_text,
            author_name,
            author_email,
            authored,
            committed,
            subject,
        ) = fields
        parents = tuple(parent for parent in parent_text.split(" ") if parent)
        authored_at = datetime.fromisoformat(authored)
        committed_at = datetime.fromisoformat(committed)
        commits.append(
            Commit(
                sha=sha,
                short_sha=short_sha,
                parents=parents,
                author_name=author_name,
                author_email=author_email,
                authored_at=authored_at,
                committed_at=committed_at,
                subject=subject,
                log_order=log_order,
                branches=(),
                merged_to_integration=False,
                patch_id="",
            )
        )
    return commits


def normalize_branch_name(ref_name: str) -> str | None:
    if ref_name.startswith("refs/heads/"):
        return ref_name.removeprefix("refs/heads/")
    if ref_name.startswith("refs/remotes/"):
        remote_ref = ref_name.removeprefix("refs/remotes/")
        if "/" not in remote_ref:
            return None
        return remote_ref.split("/", 1)[1]
    return None


def containing_branches(repository: Path, commit: str) -> tuple[str, ...]:
    published_output = git_text(
        repository,
        [
            "for-each-ref",
            "--contains",
            commit,
            "--format=%(refname)",
            "refs/remotes",
        ],
    )
    published_branches = {
        normalized
        for ref in published_output.splitlines()
        if not ref.endswith("/HEAD")
        and (normalized := normalize_branch_name(ref))
        and normalized.startswith("dev/")
    }
    if published_branches:
        return tuple(sorted(published_branches))

    local_output = git_text(
        repository,
        [
            "for-each-ref",
            "--contains",
            commit,
            "--format=%(refname)",
            "refs/heads",
        ],
    )
    local_branches = {
        normalized
        for ref in local_output.splitlines()
        if (normalized := normalize_branch_name(ref)) and normalized.startswith("dev/")
    }
    return tuple(sorted(local_branches))


def merge_source(commit: Commit) -> tuple[str, str] | None:
    match = MERGE_SOURCE_PATTERN.search(commit.subject)
    if not match:
        return None
    return match.group("branch"), match.group("target")


def is_commit_reachable(repository: Path, commit: str, reference: str) -> bool:
    result = git(
        repository,
        ["merge-base", "--is-ancestor", commit, reference],
        check=False,
    )
    if result.returncode not in (0, 1):
        message = result.stderr.decode("utf-8", errors="replace").strip()
        raise Kup50Error(f"Nie udało się sprawdzić przynależności commita {commit}: {message}")
    return result.returncode == 0


def commit_patch_id(repository: Path, commit: Commit) -> str:
    if not commit.parents:
        patch = git(
            repository,
            [
                "diff-tree",
                "--root",
                "--no-commit-id",
                "-r",
                "-p",
                "--binary",
                "--full-index",
                commit.sha,
            ],
        ).stdout
    else:
        patch = git(
            repository,
            [
                "diff",
                "--binary",
                "--full-index",
                commit.parents[0],
                commit.sha,
                "--",
            ],
        ).stdout
    if not patch.strip():
        return ""
    result = git(
        repository,
        ["patch-id", "--stable"],
        input_data=patch,
    ).stdout.decode("ascii", errors="replace").strip()
    return result.split(" ", 1)[0] if result else ""


def enrich_and_deduplicate_commits(
    repository: Path,
    commits: Sequence[Commit],
    integration_ref: str,
) -> tuple[Commit, ...]:
    integration_branch = integration_ref.rsplit("/", 1)[-1]
    enriched: list[tuple[Commit, bool]] = []
    for commit in commits:
        branches = containing_branches(repository, commit.sha)
        merge_info = merge_source(commit)
        if merge_info and len(commit.parents) > 1:
            branch, _ = merge_info
            if branch not in branches:
                branches = (*branches, branch)
        reachable = is_commit_reachable(repository, commit.sha, integration_ref)
        merged_to_integration = (
            len(commit.parents) > 1
            and merge_info is not None
            and merge_info[1].lower() == integration_branch.lower()
            and reachable
        )
        patch_id = commit_patch_id(repository, commit)
        enriched.append(
            (
                Commit(
                    sha=commit.sha,
                    short_sha=commit.short_sha,
                    parents=commit.parents,
                    author_name=commit.author_name,
                    author_email=commit.author_email,
                    authored_at=commit.authored_at,
                    committed_at=commit.committed_at,
                    subject=commit.subject,
                    log_order=commit.log_order,
                    branches=tuple(sorted(set(branches))),
                    merged_to_integration=merged_to_integration,
                    patch_id=patch_id,
                ),
                reachable,
            )
        )

    nonempty_groups: dict[str, list[tuple[Commit, bool]]] = defaultdict(list)
    without_patch_id: list[tuple[Commit, bool]] = []
    for item in enriched:
        commit, _ = item
        if len(commit.parents) > 1 or not commit.patch_id:
            without_patch_id.append(item)
        else:
            nonempty_groups[commit.patch_id].append(item)

    chosen: list[tuple[Commit, bool]] = list(without_patch_id)
    for group in nonempty_groups.values():
        group.sort(
            key=lambda item: (
                not item[1],
                -len(item[0].branches),
                item[0].authored_at,
                item[0].sha,
            )
        )
        chosen.append(group[0])

    chosen.sort(key=commit_reachability_sort_key)
    return tuple(item[0] for item in chosen)


def commit_reachability_sort_key(item: tuple[Commit, bool]) -> tuple[datetime, int]:
    return item[0].authored_at, -item[0].log_order


def commit_sort_key(commit: Commit) -> tuple[datetime, int]:
    return commit.authored_at, -commit.log_order


def filter_owned_commits(commits: Sequence[Commit], identity: Identity) -> tuple[Commit, ...]:
    email = identity.email.casefold()
    name = identity.name.casefold()
    return tuple(
        commit
        for commit in commits
        if (email and commit.author_email.casefold() == email)
        or (not email and name and commit.author_name.casefold() == name)
    )


def commit_groups_by_branch(
    commits: Sequence[Commit],
    fallback_branch: str,
) -> dict[str, list[Commit]]:
    grouped: dict[str, list[Commit]] = defaultdict(list)
    for commit in commits:
        branches = commit.branches or (fallback_branch,)
        for branch in branches:
            grouped[branch].append(commit)
    return grouped


def build_baselines(
    repository_name: str,
    commits: Sequence[Commit],
    integration_branch: str,
) -> tuple[Baseline, ...]:
    if not commits:
        return (
            Baseline(
                repository=repository_name,
                branch=integration_branch,
                commit=None,
            ),
        )

    grouped = commit_groups_by_branch(commits, integration_branch)
    baselines: list[Baseline] = []
    for branch in sorted(grouped):
        branch_commits = sorted(grouped[branch], key=commit_sort_key)
        first_commit = next(
            (commit for commit in branch_commits if len(commit.parents) <= 1),
            branch_commits[0],
        )
        baseline_hash = first_commit.parents[0] if first_commit.parents else None
        baselines.append(
            Baseline(
                repository=repository_name,
                branch=branch,
                commit=baseline_hash,
            )
        )
    return tuple(baselines)


def format_commit_date(value: datetime) -> str:
    return value.strftime("%Y-%m-%d %H:%M:%S %z")


def select_repository_urls(
    remotes: Sequence[Remote],
    repository_name: str,
    all_remotes: Sequence[Remote],
) -> tuple[str, bool, str, bool]:
    gitea_candidates = [remote for remote in remotes if remote_is_gitea(remote)]
    gitea_candidates.sort(
        key=lambda remote: (
            remote.name.lower() != "gitea",
            remote.name.lower() != "origin",
            remote.name.lower().startswith("gitea-local"),
            remote.name,
        )
    )
    if gitea_candidates:
        gitea_url, gitea_inferred = gitea_candidates[0].clean_url, False
    else:
        gitea_url = infer_gitea_url(repository_name, all_remotes) or "brak"
        gitea_inferred = gitea_url != "brak"

    gerrit_candidates = [remote for remote in remotes if remote_is_gerrit(remote)]
    gerrit_candidates.sort(key=lambda remote: remote.name)
    if gerrit_candidates:
        gerrit_url, gerrit_inferred = gerrit_candidates[0].clean_url, False
    else:
        base = infer_gerrit_base(all_remotes)
        if base:
            gerrit_url, gerrit_inferred = f"{base}{repository_name}", True
        else:
            gerrit_url, gerrit_inferred = "brak", False

    return gitea_url, gitea_inferred, gerrit_url, gerrit_inferred


def analyze_repository(
    path: Path,
    year: int,
    month: int,
    all_remotes: Sequence[Remote],
) -> RepositoryAnalysis:
    if not path.is_dir():
        raise Kup50Error(f"Brak repozytorium: {path}")
    if git(path, ["rev-parse", "--git-dir"], check=False).returncode != 0:
        raise Kup50Error(f"Katalog nie jest repozytorium Git: {path}")

    identity = repository_identity(path)
    remotes = read_remotes(path)
    gitea_url, gitea_inferred, gerrit_url, gerrit_inferred = select_repository_urls(
        remotes,
        path.name,
        all_remotes,
    )
    integration_ref = select_integration_ref(path, remotes)
    references = branch_references(path)
    if not references:
        raise Kup50Error(f"Brak lokalnych gałęzi lub tracking refs w {path}")

    commits = parse_commit_log(path, references, year, month)
    owned_commits = filter_owned_commits(commits, identity)
    integration_branch = integration_ref.rsplit("/", 1)[-1]
    commits = enrich_and_deduplicate_commits(
        path,
        owned_commits,
        integration_ref,
    )
    baselines = build_baselines(
        path.name,
        commits,
        integration_branch,
    )

    return RepositoryAnalysis(
        name=path.name,
        path=path,
        identity=identity,
        remotes=remotes,
        gitea_url=gitea_url,
        gitea_inferred=gitea_inferred,
        gerrit_url=gerrit_url,
        gerrit_inferred=gerrit_inferred,
        integration_ref=integration_ref,
        commits=commits,
        baselines=baselines,
    )


def commit_diff(repository: Path, commit: Commit) -> bytes:
    if not commit.parents:
        return git(
            repository,
            [
                "diff-tree",
                "--root",
                "--no-commit-id",
                "-r",
                "-p",
                "--binary",
                "--full-index",
                "--find-renames",
                commit.sha,
            ],
        ).stdout
    return git(
        repository,
        [
            "diff",
            "--binary",
            "--full-index",
            "--find-renames",
            commit.parents[0],
            commit.sha,
            "--",
        ],
    ).stdout


def render_patch(repository: RepositoryAnalysis, year: int, month: int) -> str:
    lines = [
        "# RAPORT KUP50 - ZESTAWIENIE ZMIAN",
        f"# Repozytorium: {repository.name}",
        f"# Okres: {year:04d}-{month:02d}",
        f"# Autor: {repository.identity.name} <{repository.identity.email}>",
        "",
    ]
    if not repository.commits:
        lines.append("# Brak commitów autora w wybranym miesiącu.")
        return "\n".join(lines) + "\n"

    for commit in repository.commits:
        lines.extend(
            [
                "#" * 80,
                f"# Commit: {commit.sha}",
                f"# Data: {format_commit_date(commit.authored_at)}",
                f"# Opis: {commit.subject}",
                f"# Gałęzie: {', '.join(commit.branches) if commit.branches else repository.integration_branch}",
            ]
        )
        if commit.merged_to_integration:
            lines.append(f"# Scalono do: {repository.integration_branch}")
        lines.append("#" * 80)
        patch = commit_diff(repository.path, commit).decode("utf-8", errors="replace")
        lines.append(patch.rstrip() if patch.strip() else "# Brak różnic w drzewie dla pierwszego rodzica.")
        lines.append("")
    return "\n".join(lines)


def tree_lines(items: Sequence[str], indent: str = "  ") -> list[str]:
    rendered: list[str] = []
    for index, item in enumerate(items):
        marker = "└── " if index == len(items) - 1 else "├── "
        rendered.append(f"{indent}{marker}{item}")
    return rendered


def render_report(
    analyses: Sequence[RepositoryAnalysis],
    year: int,
    month: int,
    generation_date: date,
    patch_names: Sequence[str],
    archive_name: str,
    baseline_name: str,
) -> str:
    identities = sorted(
        {
            f"{analysis.identity.name} <{analysis.identity.email}>"
            for analysis in analyses
        }
    )
    lines = [
        "LISTA ARTEFAKTÓW KUP50",
        "=" * 24,
        "",
        f"Okres raportu: {MONTH_NAMES[month]} {year}",
        f"Data wygenerowania: {generation_date.isoformat()}",
        f"Tożsamość autora: {', '.join(identities)}",
        (
            "Źródło danych: historia Git z gałęzi opublikowanych w repozytoriach "
            "zdalnych, uzupełniona o dostępne gałęzie lokalne."
        ),
        "",
    ]

    for index, analysis in enumerate(analyses, start=1):
        lines.extend(
            [
                f"{index}. {analysis.name}",
                f"   Gitea: {analysis.gitea_url}",
                f"   Gerrit: {analysis.gerrit_url}",
                "   Gałąź integracyjna: "
                f"{analysis.integration_ref.removeprefix('refs/remotes/').removeprefix('refs/heads/')}",
            ]
        )

        branches = sorted(
            {branch for commit in analysis.commits for branch in commit.branches}
        )
        lines.append("   Gałęzie rozwojowe:")
        lines.extend(tree_lines(branches or ["brak"], "      "))

        lines.append("   Baseline:")
        baseline_items = [
            f"{baseline.branch} -> {baseline.commit or 'brak (brak commita bazowego)'}"
            for baseline in analysis.baselines
        ]
        lines.extend(tree_lines(baseline_items, "      "))

        lines.append("   Commity autora w porządku chronologicznym:")
        if analysis.commits:
            commit_items = []
            for commit in analysis.commits:
                suffix = (
                    f" [scalenie do {analysis.integration_branch}]"
                    if commit.merged_to_integration
                    else ""
                )
                commit_items.append(
                    f"[{commit.authored_at.date().isoformat()}] "
                    f"{commit.short_sha.ljust(8)} {commit.subject}{suffix}"
                )
            lines.extend(tree_lines(commit_items, "      "))
        else:
            lines.extend(tree_lines(["brak"], "      "))
        lines.append("")

    lines.extend(
        [
            "PLIKI WYNIKOWE",
            "=" * 14,
            "",
            "Pliki zmian:",
        ]
    )
    lines.extend(tree_lines(list(patch_names), "  "))
    lines.extend(
        [
            "",
            f"Plik baseline w archiwum: {baseline_name}",
            f"Archiwum plików zmian i baseline: {archive_name}",
            "",
            "Opisy commitów zachowano dokładnie w języku i brzmieniu zapisanym w Git.",
        ]
    )
    return "\n".join(lines) + "\n"


def render_baseline_file(
    analyses: Sequence[RepositoryAnalysis],
    year: int,
    month: int,
    generation_date: date,
) -> str:
    lines = [
        "# Baseline zmian KUP50",
        f"# Okres: {year:04d}-{month:02d}",
        f"# Data wygenerowania: {generation_date.isoformat()}",
        "# Repozytorium | gałąź rozwojowa | commit baseline",
    ]
    for analysis in analyses:
        for baseline in analysis.baselines:
            lines.append(
                f"{baseline.repository} | {baseline.branch} | "
                f"{baseline.commit or 'BRAK'}"
            )
    return "\n".join(lines) + "\n"


def write_outputs(
    output_directory: Path,
    analyses: Sequence[RepositoryAnalysis],
    year: int,
    month: int,
    blocked_values: Sequence[str] = (),
) -> tuple[Path, Path, tuple[Path, ...]]:
    generated = datetime.now().date()
    date_prefix = generated.isoformat()
    period = f"{year:04d}-{month:02d}"
    report_name = f"{date_prefix}-lista-artefaktow.txt"
    archive_name = f"{date_prefix}-kup50-zmiany-{period}.tar.gz"
    baseline_name = f"{date_prefix}-baseline-repozytoriow-{period}.txt"
    patch_names = tuple(
        f"{date_prefix}-{analysis.name}-{period}.patch" for analysis in analyses
    )
    output_names = (
        report_name,
        archive_name,
        baseline_name,
        *patch_names,
    )

    def validate_unblocked(value: str) -> None:
        if any(blocked in value for blocked in blocked_values):
            raise Kup50Error(
                "Wykryto wartość z listy blokowanych w przygotowywanych danych "
                "lub nazwie pliku; nie opublikowano wyników."
            )

    for output_name in output_names:
        validate_unblocked(output_name)

    output_directory.mkdir(parents=True, exist_ok=True)
    patch_directory = output_directory / "patches"
    patch_directory.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix=".kup50-", dir=output_directory) as temporary:
        staging = Path(temporary)
        report_path = staging / report_name
        baseline_path = staging / baseline_name
        report_patch_names = list(patch_names)

        for analysis, patch_name in zip(analyses, patch_names, strict=True):
            patch_content = render_patch(analysis, year, month)
            validate_unblocked(patch_content)
            (staging / patch_name).write_text(
                patch_content,
                encoding="utf-8",
            )

        baseline_content = render_baseline_file(analyses, year, month, generated)
        validate_unblocked(baseline_content)
        baseline_path.write_text(baseline_content, encoding="utf-8")
        report_content = render_report(
            analyses,
            year,
            month,
            generated,
            [f"patches/{name}" for name in report_patch_names],
            archive_name,
            baseline_name,
        )
        validate_unblocked(report_content)
        report_path.write_text(report_content, encoding="utf-8")

        archive_path = staging / archive_name
        with tarfile.open(archive_path, mode="w:gz") as archive:
            archive.add(baseline_path, arcname=baseline_name)
            for patch_name in patch_names:
                archive.add(staging / patch_name, arcname=patch_name)

        final_paths = [
            (report_path, output_directory / report_name),
            *(
                (staging / patch_name, patch_directory / patch_name)
                for patch_name in patch_names
            ),
            (archive_path, output_directory / archive_name),
        ]
        for staged_path, final_path in final_paths:
            os.replace(staged_path, final_path)

        for patch_name in patch_names:
            obsolete_path = output_directory / patch_name
            if obsolete_path.exists():
                obsolete_path.unlink()

    final_report = output_directory / report_name
    final_archive = output_directory / archive_name
    final_patches = tuple(patch_directory / patch_name for patch_name in patch_names)
    return final_report, final_archive, final_patches


def parse_period(arguments: argparse.Namespace) -> tuple[int, int]:
    now = date.today()
    raw = arguments.period
    if raw is None:
        return arguments.year or now.year, now.month

    month_match = re.fullmatch(r"(?P<month>\d{1,2})", raw)
    if month_match:
        month = int(month_match.group("month"))
        year = arguments.year or now.year
    else:
        period_match = re.fullmatch(r"(?P<year>\d{4})-(?P<month>\d{1,2})", raw)
        if not period_match:
            raise argparse.ArgumentTypeError(
                "okres musi mieć postać M, MM albo RRRR-MM"
            )
        year = int(period_match.group("year"))
        month = int(period_match.group("month"))
        if arguments.year is not None:
            raise argparse.ArgumentTypeError(
                "--year nie można łączyć z argumentem RRRR-MM"
            )

    if not 1 <= month <= 12:
        raise argparse.ArgumentTypeError("miesiąc musi mieścić się w zakresie 1-12")
    if not 1970 <= year <= 9999:
        raise argparse.ArgumentTypeError("rok musi mieścić się w zakresie 1970-9999")
    return year, month


def argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Generuje polską listę commitów, pliki zmian i archiwum KUP50. "
            "Gałąź integracyjna jest wybierana w kolejności develop, main, master. "
            "Brak argumentu oznacza bieżący miesiąc."
        )
    )
    parser.add_argument(
        "period",
        nargs="?",
        metavar="MIESIĄC",
        help="numer miesiąca (1-12) albo pełny okres RRRR-MM",
    )
    parser.add_argument(
        "--year",
        type=int,
        metavar="ROK",
        help="rok dla argumentu miesięcznego; domyślnie rok bieżący",
    )
    return parser


def main() -> int:
    parser = argument_parser()
    arguments = parser.parse_args()
    try:
        year, month = parse_period(arguments)
    except argparse.ArgumentTypeError as error:
        parser.error(str(error))

    script_directory = Path(__file__).resolve().parent
    blocked_values = load_blocked_values(script_directory / SECRETS_CONFIG_NAME)
    repository_paths = discover_repository_paths(script_directory / CODE_DIRECTORY)

    git_executable = shutil.which("git")
    if not git_executable:
        raise Kup50Error("Nie znaleziono programu git w PATH")

    all_remotes: list[Remote] = []
    for path in repository_paths:
        if path.is_dir():
            all_remotes.extend(read_remotes(path))

    analyses = tuple(
        analyze_repository(path, year, month, all_remotes)
        for path in repository_paths
    )
    output_directory = script_directory / f"{year:04d}" / f"{month:02d}"
    report, archive, patches = write_outputs(
        output_directory,
        analyses,
        year,
        month,
        blocked_values,
    )

    print(f"Raport: {report}")
    for patch in patches:
        print(f"Plik zmian: {patch}")
    print(f"Archiwum: {archive}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Kup50Error as error:
        print(f"Błąd: {error}", file=sys.stderr)
        raise SystemExit(1)
