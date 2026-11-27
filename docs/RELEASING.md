# Releasing aurel

The version is written in one place: `VERSION` in `aurel/cli.py` (pyproject reads it from there). `aurel/cli.py` is the same file
as `bots_farm/setup_kit/aurel.py` — change the version in both.

1. Update `CHANGELOG.md` (move «Unreleased» under the new version and date) and `VERSION` in `aurel/cli.py` + the farm copy.
2. `python3 -m pytest -q tests && scripts/secret-scan.sh && scripts/test-install.sh` (needs `pip install build`).
3. Commit, then tag and push: `git tag v0.2.0 && git push origin main v0.2.0`.
4. The `release` workflow checks that the tag matches `VERSION`, runs the tests and the install checks, builds the wheel + sdist,
   writes `SHA256SUMS` and the Homebrew formula `aurel.rb`, and publishes the GitHub release with all four files.
5. Homebrew: copy `aurel.rb` from the release into the tap repository `nekrasovdmytro/homebrew-aurel` as `Formula/aurel.rb`,
   commit, push. Check: `brew update && brew upgrade aurel` (or `brew install nekrasovdmytro/aurel/aurel`) → `aurel --version`.
6. PyPI: the `pypi` job of the release workflow publishes with PyPI's trusted publishing once it is set up — on pypi.org add a
   trusted publisher (project `aurel-cli`, repository `nekrasovdmytro/aurel-cli`, workflow `release.yml`, environment `pypi`),
   then set the repository variable `PYPI_PUBLISH` to `true`. No token is stored anywhere.
7. From a clean shell: `curl -fsSL …/scripts/install.sh | sh`, `pipx install aurel-cli`, `brew install …` → `aurel --version`
   and `aurel doctor`. After that the `published` workflow repeats this every day on Linux + macOS (curl installer, pipx from
   the release tag, the Homebrew tap) — a red run means a published install broke.

`scripts/test-install.sh --brew` also installs the generated formula from a local tap — it changes this machine's Homebrew
(it may upgrade `python@3.12`), so CI runs it on a clean macOS runner.
