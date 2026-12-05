"""
File: file_utils.py
Description: CSV utility functions for reading maze data files.
"""

import csv
import json
import os
import tempfile


def read_file_to_list(curr_file, header=False, strip_trail=True):
    """
    Reads in a csv file to a list of list. If header is True, it returns a
    tuple with (header row, all rows)
    ARGS:
      curr_file: path to the current csv file.
    RETURNS:
      List of list where the component lists are the rows of the file.
    """
    analysis_list = []
    with open(curr_file) as f_analysis_file:
        data_reader = csv.reader(f_analysis_file, delimiter=",")
        for row in data_reader:
            if strip_trail:
                row = [i.strip() for i in row]
            analysis_list.append(row)

    if header:
        return analysis_list[0], analysis_list[1:]
    return analysis_list


def atomic_write_text(path, text):
    """Write `text` to `path` so a crash never leaves a half-written file: temp file in
    the same directory, flush + fsync, then os.replace. The old file stays until the swap."""
    path = os.fspath(path)
    directory = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(dir=directory, prefix="." + os.path.basename(path) + ".",
                               suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def atomic_write_json(path, obj, indent=None):
    """json.dumps first (a bad object never touches the file), then atomic_write_text."""
    atomic_write_text(path, json.dumps(obj, indent=indent))
