# FitOS backend

The shared Delta SDD Multirepo process lives in the sibling `fitos-docs`
repository. Start with `../fitos-docs/docs/dsdd.md`. Link new behavior to its
accepted cases and put each implementation plan under
`docs/plans/<proposal>/T<NN>-<name>.md`.

Run `python -m pytest --junitxml=artifacts/backend-tests.xml` after installing
`requirements-dev.txt`. Backend owns the OpenAPI specification.
