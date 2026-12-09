
# Test Errata

This file documents various issues with the 80286 test corpus that have been identified to date.

## v1_real_mode

### META `test_ct` values are incorrect

A bug in the test generator caused the values in this field to increment every generated test.
This was reported in [issue #3](https://github.com/SingleStepTests/80286/issues/3). 
This will not be corrected as it is considered trivial enough to not warrant bloating the repository.