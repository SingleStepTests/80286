## 286 Test Tools

- `compress.py` will gzip all files in the specified directory.

- `decompress.py` will un-gzip all files in the specified directory.

### MOO to JSON Converter

A script to convert the binary MOO test format to a more traditional `JSON` SST format can be found [here](https://github.com/dbalsom/moo/tree/main/python).

To convert a directory of `.MOO` or `.MOO.gz` files to `JSON`, run:

```
python python/moo2json.py <MOO input dir> <JSON output dir>
```
