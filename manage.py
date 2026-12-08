#!/usr/bin/env python
"""Django's command-line entry point for the kit's own test project.

The kit's project exists only to test the kit, so every command uses its made-up
test settings unless `--settings` or DJANGO_SETTINGS_MODULE says otherwise.
"""

import os
import sys

TEST_SETTINGS = "kitproject.test_settings"


def main():
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", TEST_SETTINGS)

    from django.core.management import execute_from_command_line

    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
