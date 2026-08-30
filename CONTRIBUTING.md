# Contributing

Thanks for helping improve DroneMet. Treat condition-scoring changes as
safety-sensitive: explain the data source, units, boundary behavior, missing-
data behavior, and why the default is conservative.

Before opening a pull request:

1. Keep network I/O in the coordinator and scoring logic pure where practical.
2. Add tests for threshold boundaries and unknown inputs.
3. Update `README.md`, translations, and `CHANGELOG.md` for user-visible changes.
4. Run:

   ```bash
   python -m compileall custom_components tests
   python -m unittest discover -s tests -t .
   ruff check .
   ruff format --check .
   ```

Never describe a green result as legal clearance or guaranteed safety. New
airspace features must expose source, freshness, geographic coverage, and
failure behavior, and should remain separate from weather until they are
reliably tested.
