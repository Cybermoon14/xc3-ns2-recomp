# Update rollback validation

The transaction persists Downloading, Downloaded, Verified, Staged, Applying, Verifying, Pending startup confirmation, Committed, Rolling back, Rolled back and Recovery required. A Windows byte lock serializes mutation. Apply waits on the original launcher process handle and checks that the game and other launcher processes have exited.

All affected existing files are verified and backed up before Applying. File replacement uses a flushed temporary file and atomic rename. New files are removed during rollback only when their observed hash matches the signed payload. Original files are restored only from verified backups. Unknown changes remain in place and set Recovery required. Repeating recovery after rollback leaves the restored bytes unchanged.

The new launcher acknowledges startup after its first rendered window at dispatcher idle. A missing or failed acknowledgment triggers rollback and restart of the previous executable. If the helper is interrupted, a normal launcher startup invokes recovery instead of opening a potentially mixed executable state. Recovery re-verifies the signature and the signed scope.

Tests stage and apply incremental and full transport, reject a mutated ZIP and disallowed archive paths, and exercise cancellation, short/failed download, low storage, concurrent lock, running game, locked file, failed startup and interruption after replacement. They also compare the original bytes after rollback and independently exercise waiting on a real Windows process handle. All mutations target isolated fixtures in project temporary storage.
