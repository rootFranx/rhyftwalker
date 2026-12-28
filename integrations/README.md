# Files for the Ligolo-ng and Chisel connections

The backend can read this folder and nothing else on your machine, and it cannot
write to it. Put here:

- the password of your Ligolo-ng API user, alone in a file such as `ligolo-password`
- the log your Chisel server writes, such as `chisel.log`

Git ignores everything in this folder except this file. Setup is described in
[docs/integrations.md](../docs/integrations.md).
