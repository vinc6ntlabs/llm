# Pi discovery in SSH terminals

Pi is installed at `~/.local/bin/pi`. The user profile adds that directory to
PATH, but the Bash rc file previously did not. A clean login shell found Pi
1.5.0; a clean interactive non-login shell failed with `Command 'pi' not found`.
The editor terminal already inherited a PATH containing the directory.

The private `~/.bashrc` now adds `~/.local/bin` when the directory exists and
is absent from PATH. The block precedes the non-interactive return so SSH
remote commands that load this file can also find Pi. The original file was
backed up. No system package or Pi installation was changed.

Run `bash tests/manual/verify_pi_shell.sh` to check login and interactive
non-login Bash from a clean environment. Both resolved the managed launcher
and returned version 1.5.0 after the change. Existing Bash terminals can load
the change with `source ~/.bashrc`; new terminals load it automatically.
