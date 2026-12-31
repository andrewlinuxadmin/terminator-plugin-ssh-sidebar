# Test before saying it is done

- Run `./test.sh` after any change to the code. Report failures as they are.
- Every new feature and fixed bug gets a test that would have caught it,
  including errors raised in clicks and timers.
- Tests run in parallel, on Wayland and on X.org, and stay fast.
- Never touch the real configuration, keyring or running Terminator.
- See "Tests" in `CONTRIBUTING.md`.
