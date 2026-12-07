# Security

toolglot makes no network calls (except `python -m toolglot.probe`, which you run yourself)
and has no runtime dependencies.

If you find a security problem, for example a schema that makes `fix()` or `validate()` hang,
or a way for `validate()` to accept arguments the original schema rejects, please report it
privately through GitHub's **Report a vulnerability** button on the repository's Security tab
instead of opening a public issue.
