# Release notes: 3.9.54-dev

## Start Here crash fix

- Fixed a `NameError` during startup caused by the Advanced tools card actions being placed in the progress refresh method. The card controls are now created while the Start Here page is built; progress refresh only updates the progress text and bar.
- No material model or input format changes from 3.9.53.
