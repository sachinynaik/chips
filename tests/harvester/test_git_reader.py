"""Git reader unit tests — no DB required."""
import shutil
import tempfile
from pathlib import Path

import git
import pytest

from chips.harvester.git_reader import (
    GitReader,
    CommitRecord,
    _MAX_FILES_FOR_COCHANGE,
)


@pytest.fixture
def local_repo_dir():
    # Create the throwaway repo under container-local /tmp (via TMPDIR), NOT the
    # pytest tmp dir — which in this harness lands on the mounted /app volume
    # where files carry a foreign uid and trip git's dubious-ownership guard.
    # A container-local, process-owned path sidesteps that with no git-config change.
    path = tempfile.mkdtemp(prefix="chips_gitreader_")
    try:
        yield Path(path)
    finally:
        shutil.rmtree(path, ignore_errors=True)


def _make_repo(path):
    repo = git.Repo.init(path)
    with repo.config_writer() as cw:
        cw.set_value("user", "name", "Tester")
        cw.set_value("user", "email", "tester@example.com")
    return repo


def test_commits_since_parses_every_real_commit_with_files(local_repo_dir):
    """Regression: commits_since() must emit the ===/--- separators _parse_log
    expects. The format string previously lacked them, so `git log` output had
    no separators, the whole log parsed as one block, and only the first commit
    (with no files) was returned — the harvester silently ingested 1 commit per
    repo. The _parse_log unit tests missed it because they fed pre-separated
    sample text, never exercising commits_since against real git."""
    repo = _make_repo(local_repo_dir)
    (local_repo_dir / "a.py").write_text("1\n")
    repo.index.add(["a.py"])
    repo.index.commit("first commit")
    (local_repo_dir / "b.py").write_text("2\n")
    (local_repo_dir / "c.py").write_text("3\n")
    repo.index.add(["b.py", "c.py"])
    repo.index.commit("second commit")

    commits = GitReader(str(local_repo_dir)).commits_since()

    assert len(commits) == 2
    assert {c.message for c in commits} == {"first commit", "second commit"}
    second = next(c for c in commits if c.message == "second commit")
    assert set(second.files_changed) == {"b.py", "c.py"}


def test_commits_since_respects_limit(local_repo_dir):
    repo = _make_repo(local_repo_dir)
    for i in range(5):
        (local_repo_dir / f"f{i}.py").write_text(f"{i}\n")
        repo.index.add([f"f{i}.py"])
        repo.index.commit(f"commit {i}")

    commits = GitReader(str(local_repo_dir)).commits_since(limit=3)
    assert len(commits) == 3


def _commit_at(repo, path, name, message, day):
    (path / name).write_text(f"{message}\n")
    repo.index.add([name])
    stamp = f"{1_767_268_800 + day * 86_400} +0000"  # 2026-01-01 + day, one distinct date per commit
    return repo.index.commit(message, author_date=stamp, commit_date=stamp)


def _read_in_pages(reader, since_sha, limit):
    """Page through one pinned range the way HarvesterDaemon.run_once does."""
    until = reader.head_sha()
    seen: list[str] = []
    for _ in range(50):
        page = reader.commits_since(since_sha=since_sha, limit=limit, until_sha=until, offset=len(seen))
        seen.extend(c.sha for c in page)
        if len(page) < limit:
            return seen
    raise AssertionError("paging never finished")


def test_commits_since_never_skips_a_backlog_larger_than_the_limit(local_repo_dir):
    # P2: `git log --max-count` is newest first, so a backlog bigger than the
    # limit returned the newest commits, the cursor jumped past the rest, and the
    # older ones were never ingested.
    repo = _make_repo(local_repo_dir)
    base = _commit_at(repo, local_repo_dir, "base.py", "base", 1)
    backlog = [_commit_at(repo, local_repo_dir, f"f{i}.py", f"c{i}", 2 + i).hexsha for i in range(7)]

    seen = _read_in_pages(GitReader(str(local_repo_dir)), base.hexsha, limit=3)

    assert seen == backlog


def test_commits_since_pages_stay_on_the_pinned_head_while_head_moves(local_repo_dir):
    repo = _make_repo(local_repo_dir)
    base = _commit_at(repo, local_repo_dir, "base.py", "base", 1)
    pinned = [_commit_at(repo, local_repo_dir, f"f{i}.py", f"c{i}", 2 + i).hexsha for i in range(4)]
    reader = GitReader(str(local_repo_dir))
    until = reader.head_sha()

    first = reader.commits_since(since_sha=base.hexsha, limit=2, until_sha=until, offset=0)
    _commit_at(repo, local_repo_dir, "late.py", "late", 20)  # lands mid-run
    second = reader.commits_since(since_sha=base.hexsha, limit=2, until_sha=until, offset=2)
    third = reader.commits_since(since_sha=base.hexsha, limit=2, until_sha=until, offset=4)

    assert [c.sha for c in first + second] == pinned
    assert third == []


@pytest.mark.parametrize("kwargs", [{"limit": 0}, {"offset": -1}, {"until_sha": "--output=/tmp/x"}])
def test_commits_since_refuses_a_bad_page(kwargs):
    reader, recorder = _reader_with_recording_git()
    with pytest.raises(ValueError):
        reader.commits_since(**kwargs)
    assert recorder.calls == []


def test_commits_since_returns_the_oldest_commits_first_when_capped(local_repo_dir):
    repo = _make_repo(local_repo_dir)
    shas = [_commit_at(repo, local_repo_dir, f"f{i}.py", f"c{i}", 1 + i).hexsha for i in range(5)]

    first_page = GitReader(str(local_repo_dir)).commits_since(limit=2)

    assert [c.sha for c in first_page] == shas[:2]


def test_commits_since_pages_through_merges_without_gaps_or_repeats(local_repo_dir):
    repo = _make_repo(local_repo_dir)
    base = _commit_at(repo, local_repo_dir, "base.py", "base", 1)
    main = repo.active_branch
    side = repo.create_head("side", base.hexsha)
    side.checkout()
    side_shas = [_commit_at(repo, local_repo_dir, f"s{i}.py", f"s{i}", 2 + i).hexsha for i in range(3)]
    main.checkout()
    main_shas = [_commit_at(repo, local_repo_dir, f"m{i}.py", f"m{i}", 5 + i).hexsha for i in range(2)]
    repo.git.merge("side", "--no-ff", "-m", "merge side")
    merge_sha = repo.head.commit.hexsha
    tail = _commit_at(repo, local_repo_dir, "tail.py", "tail", 9).hexsha

    seen = _read_in_pages(GitReader(str(local_repo_dir)), base.hexsha, limit=2)

    assert len(seen) == len(set(seen))
    assert set(seen) == {*side_shas, *main_shas, merge_sha, tail}
    order = {sha: i for i, sha in enumerate(seen)}
    for commit in repo.iter_commits(f"{base.hexsha}..HEAD"):
        for parent in commit.parents:
            if parent.hexsha in order:
                assert order[parent.hexsha] < order[commit.hexsha]  # parents before children


def test_commits_since_keeps_parents_first_when_a_child_is_dated_before_its_parent(local_repo_dir):
    # Author and commit dates are not monotone (rebase, cherry-pick, clock skew).
    # Date order would put this side commit before its own parent, so a page could
    # hold a child whose parent is only on the next page.
    repo = _make_repo(local_repo_dir)
    base = _commit_at(repo, local_repo_dir, "base.py", "base", 1)
    parent = _commit_at(repo, local_repo_dir, "p.py", "parent", 5).hexsha
    main = repo.active_branch
    repo.create_head("side", parent).checkout()
    skewed = _commit_at(repo, local_repo_dir, "s.py", "skewed child", 3).hexsha
    main.checkout()
    _commit_at(repo, local_repo_dir, "m.py", "main", 6)
    repo.git.merge("side", "--no-ff", "-m", "merge side")

    seen = _read_in_pages(GitReader(str(local_repo_dir)), base.hexsha, limit=10)

    assert seen.index(parent) < seen.index(skewed)


def test_commits_since_reads_a_page_larger_than_one_argv_chunk(local_repo_dir, monkeypatch):
    import chips.harvester.git_reader as git_reader

    monkeypatch.setattr(git_reader, "_LOG_ARGV_BUDGET", 2 * 41)  # two SHA-1 ids per call
    repo = _make_repo(local_repo_dir)
    shas = [_commit_at(repo, local_repo_dir, f"f{i}.py", f"c{i}", 1 + i).hexsha for i in range(5)]

    commits = GitReader(str(local_repo_dir)).commits_since(limit=10)

    assert [c.sha for c in commits] == shas
    assert [c.files_changed for c in commits] == [[f"f{i}.py"] for i in range(5)]


def test_commits_between_uses_an_explicit_bounded_git_range(local_repo_dir):
    repo = _make_repo(local_repo_dir)
    (local_repo_dir / "first.py").write_text("1\n")
    repo.index.add(["first.py"])
    first = repo.index.commit("first commit")
    (local_repo_dir / "second.py").write_text("2\n")
    repo.index.add(["second.py"])
    second = repo.index.commit("second commit")

    commits = GitReader(str(local_repo_dir)).commits_between(
        start_exclusive_sha=first.hexsha,
        end_inclusive_sha=second.hexsha,
        limit=10,
    )

    assert [commit.sha for commit in commits] == [second.hexsha]
    assert commits[0].message == "second commit"


# One `git log -z` page: sha, author, date, subject, then NUL-terminated paths
# (git puts a newline before the first path).
GIT_LOG_SAMPLE = "\0".join(
    [
        "abc123", "Alice", "2026-05-10T12:00:00+00:00", "Fix checkout precondition",
        "\nsrc/valet/checkout.py", "src/valet/tests/test_checkout.py",
        "def456", "Bob", "2026-05-09T09:00:00+00:00", "Add parking slot model",
        "\nsrc/parking/models.py", "src/parking/migrations/001_slots.py", "src/parking/tests/test_models.py",
        "",
    ]
)
GIT_LOG_SAMPLE_SHAS = ["abc123", "def456"]


class _RecordingGit:
    def __init__(self):
        self.calls = []

    def log(self, *args):
        self.calls.append(args)
        return ""

    def rev_list(self, *args):
        self.calls.append(args)
        return ""


def _reader_with_recording_git():
    reader = GitReader.__new__(GitReader)
    recorder = _RecordingGit()
    reader._repo = type("_Repo", (), {"git": recorder})()
    return reader, recorder


@pytest.mark.parametrize("bad", ["--output=/tmp/x", "HEAD~1", "abc", "a" * 41 + "g", " deadbeef"])
def test_commits_since_refuses_a_value_that_is_not_a_sha(bad):
    # H9: since_sha went straight into `git log` argv, so "--output=..." became an option.
    reader, recorder = _reader_with_recording_git()
    with pytest.raises(ValueError, match="not a commit SHA"):
        reader.commits_since(bad)
    assert recorder.calls == []


@pytest.mark.parametrize("field", ["start_exclusive_sha", "end_inclusive_sha"])
def test_commits_between_refuses_a_value_that_is_not_a_sha(field):
    reader, recorder = _reader_with_recording_git()
    values = {"start_exclusive_sha": "a" * 40, "end_inclusive_sha": "b" * 40}
    values[field] = "--output=/tmp/x"
    with pytest.raises(ValueError, match="not a commit SHA"):
        reader.commits_between(**values, limit=5)
    assert recorder.calls == []


def test_commits_between_passes_full_shas_after_end_of_options():
    reader, recorder = _reader_with_recording_git()
    reader.commits_between(start_exclusive_sha="a" * 40, end_inclusive_sha="b" * 7, limit=5)
    args = recorder.calls[0]
    assert args[-2:] == ("--end-of-options", f"{'a' * 40}..{'b' * 7}")


def test_parse_commits_returns_correct_count():
    reader = GitReader.__new__(GitReader)
    commits = reader._parse_log(GIT_LOG_SAMPLE, GIT_LOG_SAMPLE_SHAS)
    assert len(commits) == 2


def test_parse_commit_fields():
    reader = GitReader.__new__(GitReader)
    commits = reader._parse_log(GIT_LOG_SAMPLE, GIT_LOG_SAMPLE_SHAS)
    c = commits[0]
    assert c.sha == "abc123"
    assert c.author == "Alice"
    assert c.message == "Fix checkout precondition"
    assert "src/valet/checkout.py" in c.files_changed


def test_parse_commit_files_changed():
    reader = GitReader.__new__(GitReader)
    commits = reader._parse_log(GIT_LOG_SAMPLE, GIT_LOG_SAMPLE_SHAS)
    c = commits[1]
    assert set(c.files_changed) == {
        "src/parking/models.py",
        "src/parking/migrations/001_slots.py",
        "src/parking/tests/test_models.py",
    }


def test_cochange_pairs_from_commits():
    reader = GitReader.__new__(GitReader)
    commits = reader._parse_log(GIT_LOG_SAMPLE, GIT_LOG_SAMPLE_SHAS)
    pairs = reader._compute_cochange_pairs(commits)

    pair_set = {(a, b) for a, b, _ in pairs}
    assert ("src/valet/checkout.py", "src/valet/tests/test_checkout.py") in pair_set or \
           ("src/valet/tests/test_checkout.py", "src/valet/checkout.py") in pair_set


def test_cochange_frequency_increments_for_repeated_pairs():
    reader = GitReader.__new__(GitReader)
    double_log = GIT_LOG_SAMPLE + GIT_LOG_SAMPLE
    commits = reader._parse_log(double_log, GIT_LOG_SAMPLE_SHAS * 2)
    pairs = reader._compute_cochange_pairs(commits)

    freq = {
        tuple(sorted([a, b])): f
        for a, b, f in pairs
    }
    key = tuple(sorted(["src/valet/checkout.py", "src/valet/tests/test_checkout.py"]))
    assert freq[key] == 2


def test_compute_cochange_pairs_skips_bulk_commits():
    # A bulk commit (mass import / codegen dump) touching more files than the
    # cap must contribute ZERO co-change pairs: those files did not meaningfully
    # co-evolve, and pairing them is O(N^2) — one 8.9k-file commit implies ~40M
    # pairs. A normal focused commit still pairs as usual.
    reader = GitReader.__new__(GitReader)
    bulk_files = [f"gen/bulk_{i}.py" for i in range(_MAX_FILES_FOR_COCHANGE + 5)]
    commits = [
        CommitRecord(sha="bulk", author="A", committed_at="2026-05-01T00:00:00",
                     message="mass import", files_changed=bulk_files),
        CommitRecord(sha="focused", author="A", committed_at="2026-05-02T00:00:00",
                     message="fix", files_changed=["src/a.py", "src/b.py"]),
    ]
    pairs = reader._compute_cochange_pairs(commits)
    pair_set = {tuple(sorted([a, b])) for a, b, _ in pairs}
    assert pair_set == {("src/a.py", "src/b.py")}


def test_compute_file_signals_counts_bulk_churn_but_skips_bulk_cochange():
    # Churn must still be counted for every file in a bulk commit (the file DID
    # change), but the O(N^2) co-change pairing is skipped, so a file that only
    # ever appears in bulk commits has zero co-change entropy. Two identical bulk
    # commits would otherwise give every pair frequency 2 (clearing min-support)
    # and near-maximal entropy — this proves the cap suppresses that noise.
    reader = GitReader.__new__(GitReader)
    bulk_files = [f"gen/bulk_{i}.py" for i in range(_MAX_FILES_FOR_COCHANGE + 5)]
    commits = [
        CommitRecord(sha="bulk1", author="A", committed_at="2026-05-01T00:00:00",
                     message="dump", files_changed=bulk_files),
        CommitRecord(sha="bulk2", author="A", committed_at="2026-05-02T00:00:00",
                     message="dump", files_changed=bulk_files),
    ]
    signals = reader._compute_file_signals(commits)
    by_file = {s.file_path: s for s in signals}
    assert by_file["gen/bulk_0.py"].churn_count == 2
    assert by_file["gen/bulk_0.py"].cochange_entropy == 0.0


def test_compute_file_churn():
    reader = GitReader.__new__(GitReader)
    commits = [
        CommitRecord(sha="a", author="A", committed_at="2026-05-01T00:00:00",
                     message="m", files_changed=["foo.py", "bar.py"]),
        CommitRecord(sha="b", author="B", committed_at="2026-05-02T00:00:00",
                     message="m", files_changed=["foo.py"]),
    ]
    signals = reader._compute_file_signals(commits)
    by_file = {s.file_path: s for s in signals}
    assert by_file["foo.py"].churn_count == 2
    assert by_file["bar.py"].churn_count == 1


def test_compute_file_signals_has_zero_entropy_for_single_stable_partner():
    reader = GitReader.__new__(GitReader)
    commits = [
        CommitRecord(sha="a", author="A", committed_at="2026-05-01T00:00:00",
                     message="m", files_changed=["foo.py", "bar.py"]),
        CommitRecord(sha="b", author="B", committed_at="2026-05-02T00:00:00",
                     message="m", files_changed=["foo.py", "bar.py"]),
    ]

    signals = reader._compute_file_signals(commits)
    by_file = {s.file_path: s for s in signals}
    assert by_file["foo.py"].cochange_entropy == 0.0
    assert by_file["bar.py"].cochange_entropy == 0.0


def test_compute_file_signals_entropy_increases_with_scattered_partners():
    reader = GitReader.__new__(GitReader)
    # Each partner co-changes with foo.py twice so it clears the support threshold
    # (open decision #2: min support 2); single shared commits are noise.
    commits = [
        CommitRecord(sha="a", author="A", committed_at="2026-05-01T00:00:00",
                     message="m", files_changed=["foo.py", "bar.py"]),
        CommitRecord(sha="a2", author="A", committed_at="2026-05-01T01:00:00",
                     message="m", files_changed=["foo.py", "bar.py"]),
        CommitRecord(sha="b", author="B", committed_at="2026-05-02T00:00:00",
                     message="m", files_changed=["foo.py", "baz.py"]),
        CommitRecord(sha="b2", author="B", committed_at="2026-05-02T01:00:00",
                     message="m", files_changed=["foo.py", "baz.py"]),
        CommitRecord(sha="c", author="C", committed_at="2026-05-03T00:00:00",
                     message="m", files_changed=["foo.py", "qux.py"]),
        CommitRecord(sha="c2", author="C", committed_at="2026-05-03T01:00:00",
                     message="m", files_changed=["foo.py", "qux.py"]),
    ]

    signals = reader._compute_file_signals(commits)
    by_file = {s.file_path: s for s in signals}
    assert by_file["foo.py"].cochange_entropy > 0.0
    assert by_file["bar.py"].cochange_entropy == 0.0


def test_compute_file_signals_entropy_is_maximal_for_uniform_partner_distribution():
    reader = GitReader.__new__(GitReader)
    # Three partners, each at support 2 -> uniform distribution -> maximal entropy.
    commits = [
        CommitRecord(sha="a", author="A", committed_at="2026-05-01T00:00:00",
                     message="m", files_changed=["foo.py", "bar.py"]),
        CommitRecord(sha="a2", author="A", committed_at="2026-05-01T01:00:00",
                     message="m", files_changed=["foo.py", "bar.py"]),
        CommitRecord(sha="b", author="B", committed_at="2026-05-02T00:00:00",
                     message="m", files_changed=["foo.py", "baz.py"]),
        CommitRecord(sha="b2", author="B", committed_at="2026-05-02T01:00:00",
                     message="m", files_changed=["foo.py", "baz.py"]),
        CommitRecord(sha="c", author="C", committed_at="2026-05-03T00:00:00",
                     message="m", files_changed=["foo.py", "qux.py"]),
        CommitRecord(sha="c2", author="C", committed_at="2026-05-03T01:00:00",
                     message="m", files_changed=["foo.py", "qux.py"]),
    ]

    signals = reader._compute_file_signals(commits)
    by_file = {s.file_path: s for s in signals}
    assert by_file["foo.py"].cochange_entropy == 1.0


def test_compute_file_signals_entropy_is_lower_for_concentrated_partner_distribution():
    reader = GitReader.__new__(GitReader)
    # All partners are at support >= 2 so the threshold keeps them; the difference is
    # purely the shape of the distribution (uniform vs concentrated on one partner).
    uniform_commits = [
        CommitRecord(sha="a", author="A", committed_at="2026-05-01T00:00:00",
                     message="m", files_changed=["foo.py", "bar.py"]),
        CommitRecord(sha="a2", author="A", committed_at="2026-05-01T01:00:00",
                     message="m", files_changed=["foo.py", "bar.py"]),
        CommitRecord(sha="b", author="B", committed_at="2026-05-02T00:00:00",
                     message="m", files_changed=["foo.py", "baz.py"]),
        CommitRecord(sha="b2", author="B", committed_at="2026-05-02T01:00:00",
                     message="m", files_changed=["foo.py", "baz.py"]),
        CommitRecord(sha="c", author="C", committed_at="2026-05-03T00:00:00",
                     message="m", files_changed=["foo.py", "qux.py"]),
        CommitRecord(sha="c2", author="C", committed_at="2026-05-03T01:00:00",
                     message="m", files_changed=["foo.py", "qux.py"]),
    ]
    concentrated_commits = [
        CommitRecord(sha="a", author="A", committed_at="2026-05-01T00:00:00",
                     message="m", files_changed=["foo.py", "bar.py"]),
        CommitRecord(sha="b", author="B", committed_at="2026-05-02T00:00:00",
                     message="m", files_changed=["foo.py", "bar.py"]),
        CommitRecord(sha="c", author="C", committed_at="2026-05-03T00:00:00",
                     message="m", files_changed=["foo.py", "bar.py"]),
        CommitRecord(sha="d", author="D", committed_at="2026-05-04T00:00:00",
                     message="m", files_changed=["foo.py", "baz.py"]),
        CommitRecord(sha="d2", author="D", committed_at="2026-05-04T01:00:00",
                     message="m", files_changed=["foo.py", "baz.py"]),
    ]

    uniform = {s.file_path: s for s in reader._compute_file_signals(uniform_commits)}
    concentrated = {s.file_path: s for s in reader._compute_file_signals(concentrated_commits)}
    assert concentrated["foo.py"].cochange_entropy < uniform["foo.py"].cochange_entropy


def test_compute_file_signals_ignores_generated_partners_for_entropy():
    reader = GitReader.__new__(GitReader)
    commits = [
        CommitRecord(sha="a", author="A", committed_at="2026-05-01T00:00:00",
                     message="m", files_changed=["src/foo.py", "src/bar.py"]),
        CommitRecord(sha="b", author="B", committed_at="2026-05-02T00:00:00",
                     message="m", files_changed=["src/foo.py", "src/migrations/001_init.py"]),
    ]

    signals = reader._compute_file_signals(commits)
    by_file = {s.file_path: s for s in signals}
    assert by_file["src/foo.py"].cochange_entropy == 0.0


def test_compute_file_signals_marks_generated_kind():
    reader = GitReader.__new__(GitReader)
    commits = [
        CommitRecord(sha="a", author="A", committed_at="2026-05-01T00:00:00",
                     message="m", files_changed=["src/__generated__/api.py"]),
    ]

    signals = reader._compute_file_signals(commits)
    by_file = {s.file_path: s for s in signals}
    assert by_file["src/__generated__/api.py"].generated_kind == "generated"

# ── M2: the log is NUL-delimited, so no subject, author or path can split it ──

_TRICKY_SUBJECT = "docs: ==== release | notes ===="


def test_a_subject_with_the_old_separators_keeps_its_files_and_message(local_repo_dir):
    # M2: the log was split on "===" anywhere, so this commit was ingested with
    # no files and a truncated message.
    repo = _make_repo(local_repo_dir)
    base = _commit_at(repo, local_repo_dir, "base.py", "base", 1)
    tricky = _commit_at(repo, local_repo_dir, "notes.py", _TRICKY_SUBJECT, 2)
    after = _commit_at(repo, local_repo_dir, "after.py", "after", 3)

    commits = GitReader(str(local_repo_dir)).commits_since(base.hexsha, limit=10)

    assert [(c.sha, c.message, c.files_changed) for c in commits] == [
        (tricky.hexsha, _TRICKY_SUBJECT, ["notes.py"]),
        (after.hexsha, "after", ["after.py"]),
    ]


def test_an_author_with_a_pipe_keeps_the_author_and_date(local_repo_dir):
    # The header was split on "|", so "A|B" pushed "B" into the date field.
    repo = _make_repo(local_repo_dir)
    (local_repo_dir / "a.py").write_text("a\n")
    repo.index.add(["a.py"])
    actor = git.Actor("A|B", "ab@example.com")
    stamp = "1767268800 +0000"
    repo.index.commit("piped author", author=actor, committer=actor, author_date=stamp, commit_date=stamp)

    [commit] = GitReader(str(local_repo_dir)).commits_since(limit=10)

    assert commit.author == "A|B"
    assert commit.committed_at.startswith("2026-01-01T12:00:00")  # git prints UTC as Z or +00:00


def test_paths_that_look_like_separators_are_kept(local_repo_dir):
    # A path containing "===" split the log, and a path named "---" was taken
    # for the file-list marker and dropped.
    repo = _make_repo(local_repo_dir)
    for name in ("x===y.py", "---", "plain.py"):
        (local_repo_dir / name).write_text("x\n")
    repo.index.add(["x===y.py", "---", "plain.py"])
    repo.index.commit("separator-like paths")

    [commit] = GitReader(str(local_repo_dir)).commits_since(limit=10)

    assert sorted(commit.files_changed) == ["---", "plain.py", "x===y.py"]


def test_a_non_ascii_path_is_read_verbatim(local_repo_dir):
    # Without -z git quotes such a path: it was stored as '"\303\251.py"'.
    repo = _make_repo(local_repo_dir)
    (local_repo_dir / "\u00e9.py").write_text("x\n")
    repo.index.add(["\u00e9.py"])
    repo.index.commit("accented path")

    [commit] = GitReader(str(local_repo_dir)).commits_since(limit=10)

    assert commit.files_changed == ["\u00e9.py"]


class _ListedButNotLoggedGit:
    def __init__(self, listed: list[str], logged: list[str]):
        self._listed = listed
        self._logged = logged

    def rev_list(self, *args):
        return "\n".join(self._listed)

    def log(self, *args):
        return "\0".join(
            token for sha in self._logged for token in (sha, "A", "2026-01-01T00:00:00+00:00", "m")
        )


def test_a_page_whose_log_omits_a_listed_commit_is_refused():
    # M2: the end of a run was decided by the PARSED count, so a commit the log
    # dropped silently ended paging early or shifted later pages.
    first, second = "a" * 40, "b" * 40
    reader = GitReader.__new__(GitReader)
    reader._repo = type("_Repo", (), {"git": _ListedButNotLoggedGit([first, second], [first])})()

    listed = reader.list_range(None, "c" * 40)

    with pytest.raises(ValueError, match="did not return"):
        reader.read_commits(listed)


# ── M1: a replay range larger than the limit is read in full ──


def test_commits_between_pages_a_range_larger_than_the_limit(local_repo_dir):
    # M1: commits_between read `git log --max-count=<limit>` (newest first), so a
    # replay of a longer range ingested only its newest commits.
    repo = _make_repo(local_repo_dir)
    base = _commit_at(repo, local_repo_dir, "base.py", "base", 1)
    span = [_commit_at(repo, local_repo_dir, f"r{i}.py", f"r{i}", 2 + i).hexsha for i in range(7)]
    reader = GitReader(str(local_repo_dir))

    seen: list[str] = []
    for _ in range(10):
        page = reader.commits_between(
            start_exclusive_sha=base.hexsha, end_inclusive_sha=span[-1], limit=3, offset=len(seen)
        )
        seen.extend(c.sha for c in page)
        if len(page) < 3:
            break

    assert seen == span

class _CountingGit:
    """rev_list lists five commits; log returns whatever was asked for."""

    def __init__(self):
        self.listed = [f"{i:040x}" for i in range(1, 6)]
        self.rev_list_calls = 0

    def rev_list(self, *args):
        self.rev_list_calls += 1
        return "\n".join(self.listed)

    def log(self, *args):
        shas = list(args[args.index("--end-of-options") + 1 :])
        return "\0".join(t for sha in shas for t in (sha, "A", "2026-01-01T00:00:00+00:00", "m"))


def test_a_pinned_range_is_listed_once_for_all_its_pages():
    # R1/L1: every page re-ran rev-list over the whole range, so a backlog of N
    # commits cost N/limit full listings.
    fake = _CountingGit()
    reader = GitReader.__new__(GitReader)
    reader._repo = type("_Repo", (), {"git": fake})()
    until = "f" * 40

    pages = [reader.commits_since(limit=2, until_sha=until, offset=offset) for offset in (0, 2, 4)]

    assert [c.sha for page in pages for c in page] == fake.listed
    assert fake.rev_list_calls == 1


# ── R10: commits already in truth are dropped once per pinned range ──


def _counting_reader(fake):
    reader = GitReader.__new__(GitReader)
    reader._repo = type("_Repo", (), {"git": fake})()
    return reader


def test_known_commits_are_dropped_before_paging():
    # R10: re-listed commits already in truth filled every page of a capped run.
    fake = _CountingGit()
    reader = _counting_reader(fake)
    known = set(fake.listed[0:3:2])  # the first and third listed commits
    asked: list[list[str]] = []

    def in_truth(shas):
        asked.append(list(shas))
        return known & set(shas)

    pages = [
        reader.commits_since(limit=2, until_sha="f" * 40, offset=offset, known=in_truth)
        for offset in (0, 2)
    ]

    pending = [sha for sha in fake.listed if sha not in known]
    assert [[c.sha for c in page] for page in pages] == [pending[0:2], pending[2:3]]
    assert asked == [fake.listed]


def test_pending_commits_stay_fixed_for_the_whole_pinned_range():
    # Page 1 is ingested before page 2 is read. Asking truth again would drop page
    # 1's commits from the list, and the offset would then skip pending commits.
    fake = _CountingGit()
    reader = _counting_reader(fake)
    truth: set[str] = set()

    def in_truth(shas):
        return truth & set(shas)

    seen: list[str] = []
    while True:
        page = reader.commits_since(limit=2, until_sha="f" * 40, offset=len(seen), known=in_truth)
        seen.extend(c.sha for c in page)
        truth.update(c.sha for c in page)
        if len(page) < 2:
            break

    assert seen == fake.listed


class _ArgvRecordingGit(_CountingGit):
    def __init__(self, listed):
        super().__init__()
        self.listed = listed
        self.log_sha_chars: list[int] = []

    def log(self, *args):
        shas = list(args[args.index("--end-of-options") + 1 :])
        self.log_sha_chars.append(sum(len(sha) + 1 for sha in shas))
        return super().log(*args)


def test_a_log_call_stays_under_the_windows_command_line_limit_for_sha256():
    # R8: 500 SHA-256 ids are 32.5k characters of argv, over Windows' 32,767.
    import chips.harvester.git_reader as git_reader

    fake = _ArgvRecordingGit([f"{i:064x}" for i in range(1, 1201)])
    reader = _counting_reader(fake)

    commits = reader.read_commits(fake.listed)

    assert [c.sha for c in commits] == fake.listed
    assert max(fake.log_sha_chars) <= git_reader._LOG_ARGV_BUDGET < 32_767
