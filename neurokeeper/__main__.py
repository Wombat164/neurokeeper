"""Module entry point, so `python -m neurokeeper <engine>` works everywhere the package imports.

The console script installed by `[project.scripts]` is a generated `.exe` shim on Windows, and it
is unsigned. Managed environments that allow software by Authenticode signature therefore refuse
it while allowing `python.exe` itself - the same reason `pip.exe` can be refused on a machine where
`python -m pip` runs fine. Without this file the fallback was `python -m neurokeeper.cli`, which
nobody guesses and which no error message mentions: the shim fails with a policy message that says
nothing about the package, so the working invocation has to be rediscovered each time.

`python -m neurokeeper` is the form to reach for when the bare `neurokeeper` command is refused.
"""

from neurokeeper.cli import main

if __name__ == "__main__":
    main()
