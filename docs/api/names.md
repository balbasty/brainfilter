# Names

The lexical rules a filter reads a listing with, for tools that hold paths
as strings: how a path parses, and which metadata applies to which data
file. Import the module from the top:

```python
from brainfilter import names

names.parse_path("sub-01/meg/sub-01_task-a_meg.ds/x.res4").item
# 'sub-01/meg/sub-01_task-a_meg.ds'
```

::: brainfilter.names
    options:
      show_root_heading: false
      members:
        - parse_path
        - ParsedPath
        - applies_to
        - DATATYPES
        - INDEX_ENTITIES
        - OPTIONAL_FOLDERS
        - TOP_LEVEL_FILES
