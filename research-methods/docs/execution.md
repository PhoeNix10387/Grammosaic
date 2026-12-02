# Numerical execution

## Execution and frozen files

Use `research_methods.execution` when a host needs to run a numerical job and verify its saved files.

- `new_directory(path)` creates a fresh directory and raises `FileExistsError` if the destination exists. `seal(directory, version)` writes a manifest of the direct result files, excluding the manifest itself and mutable process state.
- `verify(directory, version, expected_id=None)` checks the manifest identity and hashes every listed file. For a reader that opens only specific files, `verify_consumed_files(directory, version, expected_id, consumed)` checks the expected manifest identity and the presence of every listed file, then hashes the named subset. Both return the manifest.
- On Linux, `run_r(action, input_dir, output_dir, *, runner, stop_requested=..., state=None, on_process_started=None)` starts the runner in a guarded process group and writes combined output to the action log. The host can register the group before R starts, request cancellation and retain the process identity for recovery. `terminate_owned` checks that identity before terminating the group.
